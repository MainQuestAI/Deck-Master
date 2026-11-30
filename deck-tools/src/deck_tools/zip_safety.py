"""Bound decompression across the members actually consumed by one reader."""

import zipfile

MAX_ZIP_MEMBER_BYTES = 50 * 1024 * 1024
MAX_ZIP_TOTAL_BYTES = 200 * 1024 * 1024
MAX_ZIP_RATIO = 100


class BoundedZipFile(zipfile.ZipFile):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._consumed = {}

    def read(self, name, pwd=None):
        info = name if isinstance(name, zipfile.ZipInfo) else self.getinfo(name)
        remaining = MAX_ZIP_TOTAL_BYTES - sum(self._consumed.values()) + self._consumed.get(info.filename, 0)
        limit = min(MAX_ZIP_MEMBER_BYTES, remaining)
        if info.file_size > limit:
            raise ValueError("压缩包成员或累计解压体积超过安全上限")
        if info.file_size > 1024 * 1024 and info.file_size > max(1, info.compress_size) * MAX_ZIP_RATIO:
            raise ValueError("压缩包压缩比异常，已拒绝读取")
        with self.open(info, pwd=pwd) as member:
            data = member.read(limit + 1)
        if len(data) > limit:
            raise ValueError("压缩包实际解压体积超过安全上限")
        self._consumed[info.filename] = len(data)
        return data


def validate_package(source):
    # python-pptx reads related parts internally; bound every part before handing it over.
    with BoundedZipFile(source) as archive:
        for info in archive.infolist():
            if not info.is_dir():
                archive.read(info)
