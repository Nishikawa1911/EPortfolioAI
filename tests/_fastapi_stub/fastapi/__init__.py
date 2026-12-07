# Тест үшін ғана: FastAPI орнатылмаған ортада маршрут функцияларын тікелей шақыруға арналған ең қарапайым алмастырғыш.
# FastAPI бар болса, бұл модуль ҚОЛДАНЫЛМАЙДЫ (tests/http_harness.py нақты TestClient-ті таңдайды).


class _Dep:
    def __init__(self, dependency):
        self.dependency = dependency


def Depends(dependency=None):
    return _Dep(dependency)


class _Param:
    def __init__(self, kind, default):
        self.kind, self.default = kind, default


def Header(default=None, **kw):
    return _Param("header", default)


def File(default=None, **kw):
    return _Param("file", default)


def Form(default=None, **kw):
    return _Param("form", default)


def Query(default=None, **kw):
    return _Param("query", default)


class UploadFile:
    def __init__(self, file, filename=None):
        self.file, self.filename = file, filename


class HTTPException(Exception):
    def __init__(self, status_code, detail=None, headers=None):
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail


class Request:
    pass


class APIRouter:
    def __init__(self, **kw):
        self.routes = []

    def _add(self, method):
        def outer(path, **kw):
            def inner(fn):
                self.routes.append((method, path, fn))
                return fn
            return inner
        return outer

    def get(self, path, **kw): return self._add("GET")(path)
    def post(self, path, **kw): return self._add("POST")(path)
    def put(self, path, **kw): return self._add("PUT")(path)
    def delete(self, path, **kw): return self._add("DELETE")(path)


class FastAPI:
    def __init__(self, **kw):
        self.routes, self.middlewares = [], []

    def include_router(self, router):
        self.routes.extend(router.routes)

    def middleware(self, kind):
        def inner(fn):
            self.middlewares.append(fn)
            return fn
        return inner

    def exception_handler(self, exc):
        def inner(fn):
            return fn
        return inner

    def get(self, path, **kw):
        def inner(fn):
            return fn
        return inner

    def mount(self, *a, **kw):
        pass
