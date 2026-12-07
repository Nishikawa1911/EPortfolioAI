class FileResponse:
    def __init__(self, path, filename=None, media_type=None, **kw):
        self.path, self.filename, self.media_type = path, filename, media_type
        self.headers = {}


class JSONResponse:
    def __init__(self, status_code=200, content=None, **kw):
        self.status_code, self.content = status_code, content
