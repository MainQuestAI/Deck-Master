"""Explicit, self-contained SVG subset; no old runtime or external resources."""
from __future__ import annotations

import re
import math
import copy
from pathlib import Path
from .paint import gradient, visible_paint
from .geometry import _parse_path, commands_to_svg_path, _parse_transform, _matrix_product, _apply_matrix, _IDENTITY
import xml.etree.ElementTree as ET


class SvgError(ValueError):
    def __init__(self, message, *, page_id=None, element_id=None, feature=None):
        super().__init__(message)
        location = message.split(':', 1)[0]
        if page_id is None:
            page_id, _, rest = location.partition('/')
            page_id = page_id or None
            if element_id is None and rest:
                element_id = rest
        self.diagnostic = {'code': 'unsupported_or_invalid_svg', 'location': location,
                           'page_id': page_id, 'element_id': element_id, 'feature': feature,
                           'detail': message,
                           'recovery': 'Correct the named SVG element or express it using supported explicit geometry.'}


XLINK_HREF = '{http://www.w3.org/1999/xlink}href'


def image_href(element: ET.Element) -> str:
    """Use the same non-empty asset ID for parsing and preview rewriting."""
    return element.get('href') or element.get(XLINK_HREF, '')


def image_elements(root: ET.Element, *, page_id: str, assets: dict[str, str]):
    """Validate references even in defs; defs remain non-rendering until use."""
    for element in root.iter():
        if element.tag.rsplit('}', 1)[-1] != 'image':
            continue
        href = image_href(element)
        if href not in assets:
            identity = element.get('id') or 'image'
            error = SvgError(f'{page_id}/{identity}: image {href!r} is not an explicitly approved asset',
                             page_id=page_id, element_id=identity, feature='image_href')
            error.diagnostic["message"] = (
                f"页面 {page_id} 的 {identity} 引用的素材 {href!r} 不在本页范围内，请核对素材 ID 和适用页面。"
            )
            raise error
        identity = element.get('id') or 'image'
        try:
            from PIL import Image
            with Image.open(Path(assets[href])) as image:
                if image.format not in ('PNG', 'JPEG'):
                    raise ValueError('approved image must be PNG/JPEG')
                image.verify()
        except (OSError, ValueError) as exc:
            raise SvgError(f'{page_id}/{identity}: approved image {href!r} is unreadable: {exc}',
                           page_id=page_id, element_id=identity, feature='image_href') from exc
        yield element, href



def parse_svg(data: bytes, *, page_id: str, assets: dict[str, str] | None = None) -> dict:
    try:
        return _parse_svg(data,page_id=page_id,assets=assets)
    except SvgError:
        raise
    except (ValueError, ET.ParseError) as exc:
        raise SvgError(f'{page_id}: {exc}') from exc


def _reject_xml_doctype_or_entities(data: bytes, *, page_id: str) -> None:
    from lxml import etree

    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    try:
        parsed = etree.fromstring(data, parser=parser)
    except etree.XMLSyntaxError as exc:
        raise SvgError(f'{page_id}: invalid XML ({exc})') from exc
    if parsed.getroottree().docinfo.doctype:
        raise SvgError(f'{page_id}: XML entities/DOCTYPE are forbidden')
    for node in parsed.iter():
        if isinstance(node, etree._Entity):
            raise SvgError(f'{page_id}: XML entities/DOCTYPE are forbidden')


def _parse_svg(data: bytes, *, page_id: str, assets: dict[str, str] | None = None) -> dict:
    _reject_xml_doctype_or_entities(data, page_id=page_id)
    root = ET.fromstring(data)
    list(image_elements(root, page_id=page_id, assets=assets or {}))
    def numbers(raw):
        return [float(x) for x in re.findall(r'[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:[eE][-+]?\d+)?', raw)]
    box = numbers(root.get('viewBox', ''))
    if len(box) != 4 or box[:2] != [0, 0] or min(box[2:]) <= 0:
        raise SvgError(f'{page_id}: require positive viewBox starting at 0 0')
    shapes = []
    definitions = {e.get('id'): e for e in root.iter() if e.get('id')}
    active_uses = set()
    def transformed(base, matrix):
        a,b,c,d,_,_=matrix
        sx=math.hypot(a,b);sy=math.hypot(c,d)
        base['stroke_width'] *= (sx+sy)/2
        if base['stroke']!='none' and (abs(sx-sy)>1e-6 or abs(a*c+b*d)>1e-6):
            raise SvgError(f"{page_id}/{base['id']}: nonuniform transformed stroke requires an explicit outline")
        if matrix == _IDENTITY:return base
        if any(isinstance(base[k],dict) for k in ('fill','stroke')):
            raise SvgError(f"{page_id}/{base['id']}: transformed gradient requires flattening paint coordinates")
        def point(x,y):return list(_apply_matrix(matrix,(x,y)))
        kind=base['kind']
        if kind=='text':
            if abs(sx-sy)>1e-6 or abs(a*c+b*d)>1e-6 or a*d-b*c<0:raise SvgError(f"{page_id}/{base['id']}: nonuniform text scaling unsupported")
            base['x'],base['y']=point(base['x'],base['y']);base['font_size']*=sx
            base['rotation']=math.degrees(math.atan2(b,a));base['letter_spacing']*=sx
            if 'text_width' in base:
                base['text_width'] *= sx
                base['text_height'] *= sx
                for run in base.get('runs', []):
                    run['font_size'] *= sx
        elif kind in ('circle','ellipse') and abs(sx-sy)<1e-6 and abs(base['width']-base['height'])<1e-6 and abs(a*c+b*d)<1e-6:
            cx,cy=point(base['x']+base['width']/2,base['y']+base['height']/2)
            base.update(x=cx-base['width']*sx/2,y=cy-base['height']*sy/2,width=base['width']*sx,height=base['height']*sy)
        elif kind in ('rect','circle','ellipse'):
            x,y,w,h=base['x'],base['y'],base['width'],base['height']
            if abs(b)<1e-9 and abs(c)<1e-9 and a>0 and d>0:
                base.update(x=a*x+matrix[4],y=d*y+matrix[5],width=w*a,height=h*d,rx=base.get('rx',0)*min(a,d))
            else:
                if kind=='rect':
                    if base.get('rx'):raise SvgError(f"{page_id}/{base['id']}: rotated rounded rect requires explicit path")
                    pts=[[x,y],[x+w,y],[x+w,y+h],[x,y+h]]
                else:
                    # Include analytic extrema; do not infer bounds from four samples.
                    rx,ry=w/2,h/2
                    angles=[i*math.pi/64 for i in range(128)]
                    angles += [math.atan2(c*ry,a*rx)+j*math.pi for j in (0,1)]
                    angles += [math.atan2(d*ry,b*rx)+j*math.pi for j in (0,1)]
                    pts=[[x+rx+rx*math.cos(t),y+ry+ry*math.sin(t)] for t in sorted(t%(2*math.pi) for t in angles)]
                base['kind']='polygon';base['points']=[point(*p) for p in pts]
        elif 'points' in base:base['points']=[point(*p) for p in base['points']]
        elif 'commands' in base:
            base['commands']=[{op:dict(zip(('x','y'),point(p['x'],p['y'])))} if op!='close' else command for command in base['commands'] for op,p in command.items()]
        return base
    def styled(el):
        tag = el.tag.split('}')[-1]
        el = copy.deepcopy(el)
        if el.get('style'):
            for declaration in el.attrib.pop('style').split(';'):
                if not declaration.strip():continue
                if ':' not in declaration:
                    raise SvgError(f'{page_id}/{el.get("id", tag)}: malformed style declaration {declaration.strip()!r}')
                key,value=declaration.split(':',1)
                if key.strip() not in ('fill','stroke','stroke-width','stroke-linecap','stroke-linejoin','stroke-miterlimit','opacity','fill-opacity','stroke-opacity','font-family','font-size','font-weight','letter-spacing','text-anchor'):
                    raise SvgError(f'{page_id}: unsupported style property {key}')
                el.set(key.strip(),value.strip())
        return el

    def visit(el, inherited, matrix=_IDENTITY):
        tag = el.tag.split('}')[-1]
        el = styled(el)
        matrix=_matrix_product(matrix,_parse_transform(el.attrib.pop('transform',None),element_id=el.get('id',tag)))
        attrs = {**inherited, **el.attrib}
        identity = el.get('id', tag)
        for key in el.attrib:
            if key.startswith('on') or key in ('style', 'transform', 'filter', 'mask', 'clip-path') or (key.endswith('href') and tag not in ('use','image')):
                raise SvgError(f'{page_id}/{identity}: unsupported {key}; flatten to explicit geometry')
        common={'id','fill','stroke','stroke-width','stroke-linecap','stroke-linejoin','stroke-miterlimit','opacity','fill-opacity','stroke-opacity','font-family','font-size','font-weight','letter-spacing','text-anchor'}
        geometry={'svg':{'viewBox','width','height','version','preserveAspectRatio'},'g':set(),'rect':{'x','y','width','height','rx','ry'},'circle':{'cx','cy','r'},'ellipse':{'cx','cy','rx','ry'},'line':{'x1','y1','x2','y2'},'polygon':{'points'},'polyline':{'points'},'path':{'d'},'text':{'x','y'},'tspan':{'x','y','dx','dy'},'image':{'href','{http://www.w3.org/1999/xlink}href','x','y','width','height','preserveAspectRatio'},'use':{'href','{http://www.w3.org/1999/xlink}href','x','y','width','height'}}
        if tag in geometry:
            unknown=[k for k in el.attrib if k not in common|geometry[tag] and not k.startswith('data-')]
            if unknown:raise SvgError(f'{page_id}/{identity}: unsupported attribute {unknown[0]}; provide explicit supported geometry')
        if tag=='defs':return
        if tag=='use':
            href=image_href(el)
            if not href.startswith('#') or href[1:] not in definitions or href in active_uses:
                raise SvgError(f'{page_id}/{identity}: unresolved or cyclic local use')
            target=copy.deepcopy(definitions[href[1:]])
            if target.tag.split('}')[-1]=='symbol':
                target.tag='{http://www.w3.org/2000/svg}g'
                vb=numbers(target.attrib.pop('viewBox',''))
                target.attrib.pop('preserveAspectRatio',None)
                if vb:
                    if len(vb)!=4 or min(vb[2:])<=0 or not el.get('width') or not el.get('height'):
                        raise SvgError(f'{page_id}/{identity}: symbol viewBox needs positive explicit use width/height')
                    k=min(float(el.get('width'))/vb[2],float(el.get('height'))/vb[3])
                    tx=(float(el.get('width'))-vb[2]*k)/2-vb[0]*k
                    ty=(float(el.get('height'))-vb[3]*k)/2-vb[1]*k
                    target.set('transform',f'translate({tx} {ty}) scale({k})')
            active_uses.add(href)
            translated=_matrix_product(matrix,(1.,0.,0.,1.,float(el.get('x',0)),float(el.get('y',0))))
            visit(target,{k:v for k,v in attrs.items() if k in ('fill','stroke','stroke-width','stroke-linecap','stroke-linejoin','stroke-miterlimit','opacity','fill-opacity','stroke-opacity','font-family','font-size','font-weight','letter-spacing','text-anchor')},translated);active_uses.remove(href);return
        if any('url(' in value for key,value in el.attrib.items() if key not in ('fill','stroke')):
            raise SvgError(f'{page_id}/{identity}: unsupported referenced property')
        if tag in ('title', 'desc', 'metadata'):
            return
        if tag not in ('svg','g','rect','circle','ellipse','line','polygon','polyline','path','text','tspan','image'):
            raise SvgError(f'{page_id}/{identity}: unsupported {tag}; provide native geometry')
        inherited_keys=('fill','stroke','stroke-width','stroke-linecap','stroke-linejoin','stroke-miterlimit','font-family','font-size','font-weight','text-anchor','letter-spacing','opacity','fill-opacity','stroke-opacity')
        if tag in ('svg','g'):
            style={key:attrs[key] for key in inherited_keys if key in attrs}
            if tag == 'g':
                style['data-group'] = el.get('id') or inherited.get('data-group', '')
            # SVG group opacity multiplies ancestor opacity.
            if 'opacity' in el.attrib:
                style['opacity']=str(float(inherited.get('opacity','1'))*float(el.attrib['opacity']))
            opacity = float(style.get('opacity', '1'))
            own_opacity = float(el.get('opacity', '1'))
            if not math.isfinite(own_opacity) or not 0 <= own_opacity <= 1 or not math.isfinite(opacity) or not 0 <= opacity <= 1:
                raise SvgError(f'{page_id}/{identity}: invalid group opacity')
            before = len(shapes)
            for child in el: visit(child,style,matrix)
            if 0 < opacity < 1:
                # SVG composites the group first. Flattening alpha into multiple
                # paints changes overlap colors, even fill+stroke on one object.
                paints = sum(int(shape['kind'] != 'line' and visible_paint(shape['fill']) and shape['fill_opacity'] > 0) +
                             int(visible_paint(shape['stroke']) and shape['stroke_width'] > 0 and shape['stroke_opacity'] > 0)
                             for shape in shapes[before:] if shape['opacity'] > 0)
                if paints > 1:
                    raise SvgError(f'{page_id}/{identity}: group opacity requires a single paint operation; '
                                   'redraw as explicit opaque geometry before compiling',
                                   page_id=page_id, element_id=identity, feature='group_opacity')
            return
        def num(key, default=0):
            raw=attrs.get(key,str(default))
            try:
                value=float(raw)
                if not math.isfinite(value):raise ValueError()
                return value
            except ValueError: raise SvgError(f'{page_id}/{identity}: {key} must use unitless pixels')
        base=dict(id=identity,kind=tag,fill=attrs.get('fill','#000000'),stroke=attrs.get('stroke','none'),stroke_width=num('stroke-width',1),stroke_linecap=attrs.get('stroke-linecap','butt'),stroke_linejoin=attrs.get('stroke-linejoin','miter'),stroke_miterlimit=num('stroke-miterlimit',4),opacity=num('opacity',1),fill_opacity=num('fill-opacity',1),stroke_opacity=num('stroke-opacity',1),atom_id=el.get('data-atom-id'),node_ref=el.get('data-node-ref'),edge_ref=el.get('data-edge-ref'))
        if attrs.get('data-group'):
            base['group'] = attrs['data-group']
        if el.get('data-native-table') == 'true':
            base['native_table'] = True
        if el.get('data-table-id'):
            base['table_id'] = el.get('data-table-id')
            if tag == 'rect':
                # Rounded rectangles become paths below; retain their actual
                # frame semantics without changing emitted native geometry.
                base['table_frame'] = True
        if any(not 0 <= base[key] <= 1 for key in ('opacity','fill_opacity','stroke_opacity')) or base['stroke_width'] < 0:
            raise SvgError(f'{page_id}/{identity}: invalid opacity or stroke width')
        if 'opacity' in el.attrib:
            base['opacity'] = float(inherited.get('opacity',1))*float(el.attrib['opacity'])
        try:
            base['fill']=gradient(base['fill'],definitions,f'{page_id}/{identity}')
            base['stroke']=gradient(base['stroke'],definitions,f'{page_id}/{identity}')
        except ValueError as exc:
            raise SvgError(str(exc)) from exc
        if tag=='image':
            href=image_href(el)
            if href not in (assets or {}):raise SvgError(f'{page_id}/{identity}: image is not an explicitly approved asset')
            if matrix!=_IDENTITY:raise SvgError(f'{page_id}/{identity}: transformed image needs explicit axis-aligned bounds')
            if el.get('preserveAspectRatio','xMidYMid meet') not in ('xMidYMid meet','xMidYMid slice','none'):
                raise SvgError(f'{page_id}/{identity}: unsupported image preserveAspectRatio')
            if base['opacity']!=1:raise SvgError(f'{page_id}/{identity}: image opacity requires flattened approved asset')
            base.update(x=num('x'),y=num('y'),width=num('width'),height=num('height'),asset_path=assets[href],fit={'none':'stretch','xMidYMid slice':'cover'}.get(el.get('preserveAspectRatio'),'contain'))
            if min(base['width'],base['height'])<=0:raise SvgError(f'{page_id}/{identity}: image bounds must be positive')
            shapes.append(base);return
        if tag=='text':
            if base['stroke']!='none':
                raise SvgError(f'{page_id}/{identity}: stroked text is outside the declared subset; flatten text paint to explicit geometry')
            def finite(raw, label):
                try:
                    value=float(raw)
                except (TypeError, ValueError):
                    raise SvgError(f'{page_id}/{identity}: {label} must use unitless pixels')
                if not math.isfinite(value):
                    raise SvgError(f'{page_id}/{identity}: {label} must use unitless pixels')
                return value
            children=list(el)
            if any(x.tag.split('}')[-1]!='tspan' for x in children):
                raise SvgError(f'{page_id}/{identity}: only direct tspan in text')
            runs=[]
            if el.text and el.text.strip(): runs.append((el.text,{**attrs,'opacity':str(base['opacity'])}))
            cursor={**attrs}
            for child in children:
                child = styled(child)
                unknown = [key for key in child.attrib if key not in common | geometry['tspan'] and not key.startswith('data-')]
                if unknown:
                    raise SvgError(f'{page_id}/{identity}: unsupported tspan attribute {unknown[0]}')
                if list(child): raise SvgError(f'{page_id}/{identity}: nested tspan unsupported')
                if runs and not any(k in child.attrib for k in ('x','y','dy')):
                    raise SvgError(f'{page_id}/{identity}: inline tspan requires explicit x position')
                c={**attrs,**child.attrib}
                local_opacity = finite(child.get('opacity',1),'opacity')
                if not 0 <= local_opacity <= 1:
                    raise SvgError(f'{page_id}/{identity}: invalid tspan opacity')
                c['opacity']=str(base['opacity']*local_opacity)
                c['x']=child.attrib.get('x',cursor.get('x','0'))
                baseline=child.attrib.get('y',cursor.get('y','0'))
                c['y']=str(finite(baseline,'y')+finite(child.attrib.get('dy','0'),'dy'))
                if 'dx' in c: c['x']=str(finite(c['x'],'x')+finite(c['dx'],'dx'))
                runs.append((child.text or '',c));cursor=c
                if child.tail and child.tail.strip(): raise SvgError(f'{page_id}/{identity}: trailing inline text unsupported')
            if not any(text.strip() for text, _ in runs):
                raise SvgError(f'{page_id}/{identity}: empty text has no editable content to deliver')
            if el.get('data-text-width'):
                # Explicit author bounds preserve a paragraph as one editable box.
                base['runs'] = [dict(text=text,
                    font_size=finite(a.get('font-size', 24), 'font-size'),
                    font_family=a.get('font-family', 'Noto Sans SC').split(',')[0].strip(' \"\''),
                    bold=a.get('font-weight', '400') in ('bold', '600', '700', '800', '900'),
                    fill=gradient(a.get('fill', base['fill']), definitions, f'{page_id}/{identity}'),
                    opacity=finite(a.get('opacity', base['opacity']), 'opacity'),
                    fill_opacity=finite(a.get('fill-opacity', base['fill_opacity']), 'fill-opacity'))
                    for text, a in runs]
                text = ''.join(text for text, _ in runs)
                runs = [(text, {**attrs, 'opacity': str(base['opacity'])})]
                base['text_width'] = num('data-text-width')
                base['text_height'] = num('data-text-height', num('font-size', 24) * 3)
                base['bullet'] = el.get('data-bullet') == 'true'
            for i,(text,a) in enumerate(runs):
                run_paint = {key:finite(a.get(key.replace('_','-'),base[key]),key)
                             for key in ('opacity','fill_opacity','stroke_opacity')}
                if any(not 0 <= value <= 1 for value in run_paint.values()):
                    raise SvgError(f'{page_id}/{identity}: invalid tspan opacity')
                if a.get('stroke','none') != 'none':
                    raise SvgError(f'{page_id}/{identity}: stroked text outside supported subset')
                shapes.append(transformed({**base,**run_paint,'id':f'{identity}:{i}','text':text,'x':finite(a.get('x',0),'x'), 'y':finite(a.get('y',0),'y'), 'font_size':finite(a.get('font-size',24),'font-size'), 'font_family':a.get('font-family','Noto Sans SC').split(',')[0].strip(' \"\''), 'letter_spacing':finite(a.get('letter-spacing',0),'letter-spacing'),'bold':a.get('font-weight','400') in ('bold','600','700','800','900'),'anchor':a.get('text-anchor','start'),'fill':gradient(a.get('fill',base['fill']),definitions,f'{page_id}/{identity}')},matrix))
            return
        if tag=='tspan': raise SvgError(f'{page_id}/{identity}: orphan tspan')
        if tag=='rect':
            rx=num('rx',num('ry'));ry=num('ry',rx)
            x,y,w,h=num('x'),num('y'),num('width'),num('height')
            if min(w,h,rx,ry)<0:raise SvgError(f'{page_id}/{identity}: rectangle dimensions cannot be negative')
            rx=min(rx,w/2);ry=min(ry,h/2)
            if rx and ry:
                path=f'M{x+rx} {y} H{x+w-rx} A{rx} {ry} 0 0 1 {x+w} {y+ry} V{y+h-ry} A{rx} {ry} 0 0 1 {x+w-rx} {y+h} H{x+rx} A{rx} {ry} 0 0 1 {x} {y+h-ry} V{y+ry} A{rx} {ry} 0 0 1 {x+rx} {y} Z'
                base['kind']='path';base['commands']=parse_path(commands_to_svg_path(_parse_path(path,element_id=identity)),identity)
            else:base.update(x=x,y=y,width=w,height=h,rx=0)
        elif tag in ('circle','ellipse'):
            rx=num('r') if tag=='circle' else num('rx');ry=num('r') if tag=='circle' else num('ry')
            base.update(x=num('cx')-rx,y=num('cy')-ry,width=2*rx,height=2*ry)
        elif tag=='line': base['points']=[[num('x1'),num('y1')],[num('x2'),num('y2')]]
        elif tag in ('polygon','polyline'):
            pts=numbers(attrs.get('points',''))
            if len(pts)<4 or len(pts)%2: raise SvgError(f'{page_id}/{identity}: invalid points')
            base['points']=[pts[i:i+2] for i in range(0,len(pts),2)]
        elif tag=='path': base['commands']=parse_path(commands_to_svg_path(_parse_path(attrs.get('d',''),element_id=identity)),f'{page_id}/{identity}')
        shapes.append(transformed(base,matrix))
    visit(root,{})
    return dict(page_id=page_id,width=box[2],height=box[3],shapes=shapes)


MAX_PATH_COMMANDS = 10_000
MAX_PATH_COORD = 1e6


def parse_path(d: str, identity: str) -> list:
    """M/L/H/V/C/Q/Z, including relative forms; curves flattened to 0.2px."""
    tokens=re.findall(r'[A-Za-z]|[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:[eE][-+]?\d+)?',d)
    if re.sub(r'[\s,]','',re.sub(r'[A-Za-z]|[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:[eE][-+]?\d+)?','',d)):
        raise SvgError(f'{identity}: invalid path data')
    out=[]; pos=[0.,0.]; start=pos[:]; i=0; command=None
    def emit(p):
        if len(out) >= MAX_PATH_COMMANDS:
            raise SvgError(f'{identity}: path exceeds maximum segment limit ({MAX_PATH_COMMANDS})')
        out.append({'lineTo':dict(x=p[0],y=p[1])})
    def curve(points,depth=0):
        for pt in points:
            if not (math.isfinite(pt[0]) and math.isfinite(pt[1])) or max(abs(pt[0]), abs(pt[1])) > MAX_PATH_COORD:
                raise SvgError(f'{identity}: path curve coordinates exceed safe range')
        a,b=points[0],points[-1]
        dx, dy = b[0] - a[0], b[1] - a[1]
        length_squared = dx * dx + dy * dy
        distances = []
        for p in points[1:-1]:
            # Distance to the finite chord also detects collinear backtracking.
            projection = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length_squared if length_squared else 0
            projection = max(0, min(1, projection))
            distances.append(math.hypot(p[0] - a[0] - projection * dx,
                                        p[1] - a[1] - projection * dy))
        error = max(distances)
        if error<=.2 or depth>=16: emit(b);return
        levels=[points]
        while len(levels[-1])>1:
            row=levels[-1];levels.append([[(u[0]+v[0])/2,(u[1]+v[1])/2] for u,v in zip(row,row[1:])])
        curve([row[0] for row in levels],depth+1);curve([row[-1] for row in reversed(levels)],depth+1)
    while i<len(tokens):
        if tokens[i].isalpha(): command=tokens[i];i+=1
        if command is None: raise SvgError(f'{identity}: missing path command')
        op=command.upper();relative=command.islower()
        if op=='Z': out.append({'close':{}});pos=start[:];command=None;continue
        counts={'M':2,'L':2,'H':1,'V':1,'C':6,'Q':4}
        if op not in counts: raise SvgError(f'{identity}: unsupported path command {command}')
        n=counts[op]
        try: vals=list(map(float,tokens[i:i+n]))
        except ValueError: raise SvgError(f'{identity}: incomplete path command')
        if len(vals)!=n: raise SvgError(f'{identity}: incomplete path command')
        i+=n
        if op in ('H','V'):
            new=pos[:];axis=0 if op=='H' else 1;new[axis]=vals[0]+(pos[axis] if relative else 0);emit(new);pos=new
        else:
            points=[[vals[j]+(pos[0] if relative else 0),vals[j+1]+(pos[1] if relative else 0)] for j in range(0,n,2)]
            if op=='M': out.append({'moveTo':dict(x=points[0][0],y=points[0][1])});start=points[0];command='l' if relative else 'L'
            elif op=='L': emit(points[0])
            else: curve([pos]+points)
            pos=points[-1]
    return out
