# http_harness.py - 8-этап: HTTP деңгейіндегі тесттер үшін клиент.
# FastAPI + httpx орнатылған болса - НАҚТЫ FastAPI TestClient (толық HTTP стегі: маршрут, тәуелділік, қате өңдегіштер,
# middleware). Орнатылмаған болса - tests/_fastapi_stub арқылы НАҚТЫ маршрут функциялары мен НАҚТЫ тәуелділіктер
# (JWT тексеру, рөлдер) шақырылады; тек HTTP тасымалы мен FastAPI-дің өзі модельденеді. Режим client.mode-та жазылады.
from __future__ import annotations

import inspect
import io
import json as jsonlib
import logging
import re
import sys
import typing
from pathlib import Path
from urllib.parse import parse_qs, urlparse

STUB_DIR = Path(__file__).resolve().parent / "_fastapi_stub"


class Resp:
    def __init__(self, status_code, body=None, content=b"", headers=None):
        self.status_code, self._body, self.content, self.headers = status_code, body, content, headers or {}
        if body is not None and not content:
            self.content = jsonlib.dumps(body, ensure_ascii=False, default=str).encode()

    def json(self):
        return self._body if self._body is not None else jsonlib.loads(self.content or b"null")

    @property
    def text(self):
        return self.content.decode("utf-8", "replace")


def real_fastapi_available() -> bool:
    try:
        import fastapi  # noqa: F401
        import httpx  # noqa: F401
        import multipart  # noqa: F401
        return "_fastapi_stub" not in (getattr(fastapi, "__file__", "") or "")
    except ImportError:
        return False


class RealClient:
    mode = "fastapi"

    def __init__(self):
        from fastapi.testclient import TestClient
        from app.main import create_app
        self._c = TestClient(create_app(), raise_server_exceptions=False)

    def request(self, method, url, headers=None, json=None, data=None, files=None):
        return self._c.request(method, url, headers=headers or {}, json=json, data=data, files=files)

    def get(self, url, **kw): return self.request("GET", url, **kw)
    def post(self, url, **kw): return self.request("POST", url, **kw)
    def put(self, url, **kw): return self.request("PUT", url, **kw)
    def delete(self, url, **kw): return self.request("DELETE", url, **kw)


class StubClient:
    mode = "stub"

    def __init__(self):
        if str(STUB_DIR) not in sys.path:
            sys.path.insert(0, str(STUB_DIR))
        import fastapi
        assert "_fastapi_stub" in fastapi.__file__, "нақты FastAPI табылды - RealClient қолданыңыз"
        from app.routers import admin, auth, portfolio, practice, report, teacher, validator
        from app.config import load_dotenv
        from app.database import init_db
        from app import state
        load_dotenv()
        init_db()
        state.init_evaluator()
        self.routes = []
        for mod in (auth, portfolio, teacher, admin, report, practice, validator):
            for method, path, fn in mod.router.routes:
                rx = re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", path) + "$")
                self.routes.append((method, rx, fn))
        self.log = logging.getLogger("eportfolio.errors")

    # ---------------------------------------------------------------- тәуелділіктерді шешу
    def _call(self, fn, ctx):
        from fastapi import HTTPException, UploadFile, _Dep, _Param
        from pydantic import BaseModel, ValidationError
        hints = typing.get_type_hints(fn)
        kwargs = {}
        for name, p in inspect.signature(fn).parameters.items():
            ann, d = hints.get(name, str), p.default
            if isinstance(d, _Dep):
                kwargs[name] = self._call(d.dependency, ctx)
            elif isinstance(d, _Param):
                if d.kind == "header":
                    kwargs[name] = ctx["headers"].get(name.replace("_", "-").lower(), d.default)
                elif d.kind == "file":
                    f = ctx["files"].get(name)
                    if f is None:
                        raise HTTPException(422, "Файл берілмеді")
                    kwargs[name] = UploadFile(io.BytesIO(f[1]), f[0])
                elif d.kind == "form":
                    if name in ctx["form"]:
                        kwargs[name] = self._conv(ctx["form"][name], ann)
                    elif d.default is ...:
                        raise HTTPException(422, f"{name} өрісі жоқ")
                    else:
                        kwargs[name] = d.default
                else:
                    kwargs[name] = self._conv(ctx["query"].get(name, d.default), ann)
            elif inspect.isclass(ann) and issubclass(ann, BaseModel):
                try:
                    body = ctx["json"] if ctx["json"] is not None else {}
                    kwargs[name] = ann.model_validate(body) if hasattr(ann, "model_validate") else ann(**body)
                except (ValidationError, TypeError) as exc:
                    raise HTTPException(422, [{"msg": str(exc)[:200]}])
            elif name in ctx["path"]:
                kwargs[name] = self._conv(ctx["path"][name], ann)
            elif name in ctx["query"]:
                kwargs[name] = self._conv(ctx["query"][name], ann)
            elif d is not inspect.Parameter.empty:
                kwargs[name] = d
            else:
                raise HTTPException(422, f"{name} жоқ")
        return fn(**kwargs)

    @staticmethod
    def _conv(value, ann):
        from fastapi import HTTPException
        if value is None:
            return None
        args = [a for a in typing.get_args(ann) if a is not type(None)]
        target = args[0] if args else ann
        try:
            if target is int:
                return int(value)
            if target is float:
                return float(value)
            if target is bool:
                if str(value).lower() in ("1", "true", "yes", "on"):
                    return True
                if str(value).lower() in ("0", "false", "no", "off"):
                    return False
                raise ValueError(value)
        except (TypeError, ValueError):
            raise HTTPException(422, [{"msg": "жарамсыз мән"}])
        return value

    def request(self, method, url, headers=None, json=None, data=None, files=None):
        from fastapi import HTTPException
        from fastapi.responses import FileResponse
        from app.errors import GENERIC_500, AppError
        u = urlparse(url)
        ctx = {"headers": {k.lower(): v for k, v in (headers or {}).items()}, "json": json,
               "form": {k: str(v) for k, v in (data or {}).items()},
               "files": {k: (v[0], v[1]) for k, v in (files or {}).items()},
               "query": {k: v[0] for k, v in parse_qs(u.query).items()}}
        for m, rx, fn in self.routes:
            mt = rx.match(u.path)
            if not mt:
                continue
            if m != method:
                continue
            ctx["path"] = mt.groupdict()
            try:
                res = self._call(fn, ctx)
            except AppError as e:
                return Resp(e.status_code, {"detail": e.detail})
            except HTTPException as e:
                return Resp(e.status_code, {"detail": e.detail})
            except Exception as e:   # main.py-дегі өңдегіш сияқты: техникалық мәлімет тек логта
                self.log.error("Өңделмеген қате: %s %s", method, u.path, exc_info=e)
                return Resp(500, {"detail": GENERIC_500})
            if isinstance(res, FileResponse):
                return Resp(200, None, Path(res.path).read_bytes(),
                            {"content-disposition": f"attachment; filename*=utf-8''{res.filename}"})
            return Resp(200, jsonlib.loads(jsonlib.dumps(res, ensure_ascii=False, default=str)))
        allowed = any(rx.match(u.path) for _, rx, _ in self.routes)
        return Resp(405 if allowed else 404, {"detail": "Method Not Allowed" if allowed else "Not Found"})

    def get(self, url, **kw): return self.request("GET", url, **kw)
    def post(self, url, **kw): return self.request("POST", url, **kw)
    def put(self, url, **kw): return self.request("PUT", url, **kw)
    def delete(self, url, **kw): return self.request("DELETE", url, **kw)


def make_client():
    return RealClient() if real_fastapi_available() else StubClient()
