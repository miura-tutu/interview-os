from __future__ import annotations

from pathlib import Path
import secrets

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from backend.app.config import settings
from backend.app.workflows import workflow_service


STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(title=settings.app_name, version="0.1.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.middleware("http")
async def optional_demo_auth(request, call_next):
    """Protect public demos when both demo credentials are configured."""
    if not settings.demo_username or not settings.demo_password or request.url.path == "/health":
        return await call_next(request)
    authorization = request.headers.get("Authorization", "")
    try:
        scheme, encoded = authorization.split(" ", 1)
        import base64

        username, password = base64.b64decode(encoded).decode("utf-8").split(":", 1)
    except (ValueError, UnicodeDecodeError):
        scheme = username = password = ""
    if (
        scheme.lower() != "basic"
        or not secrets.compare_digest(username, settings.demo_username)
        or not secrets.compare_digest(password, settings.demo_password)
    ):
        return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="InterviewOS Demo"'})
    return await call_next(request)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "interview-os"}


@app.post("/api/workflows", status_code=status.HTTP_202_ACCEPTED)
async def create_workflow(
    background_tasks: BackgroundTasks,
    company: str = Form(...),
    position: str = Form(...),
    jd: str = Form(...),
    related_work: str = Form(""),
    resume: UploadFile = File(...),
) -> dict[str, object]:
    company = company.strip()
    position = position.strip()
    jd = jd.strip()
    if not company or not position or not jd:
        raise HTTPException(422, "公司、岗位和 JD 均不能为空")
    if not resume.filename or not resume.filename.lower().endswith(".tex"):
        raise HTTPException(422, "简历必须是 .tex 文件")

    content = await resume.read(settings.max_resume_bytes + 1)
    if len(content) > settings.max_resume_bytes:
        raise HTTPException(413, f"简历不能超过 {settings.max_resume_bytes} 字节")
    try:
        resume_text = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(422, "简历必须使用 UTF-8 编码") from exc

    workflow = workflow_service.create(company=company, position=position)
    background_tasks.add_task(
        workflow_service.execute,
        workflow,
        jd=jd,
        resume=resume_text,
        related_work=related_work.strip(),
    )
    return workflow.public()


@app.get("/api/workflows/{workflow_id}")
async def get_workflow(workflow_id: str) -> dict[str, object]:
    workflow = workflow_service.get(workflow_id)
    if workflow is None:
        raise HTTPException(404, "任务不存在")
    return workflow.public()


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")
