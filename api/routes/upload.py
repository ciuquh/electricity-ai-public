"""机密数据上传接口

供公司内部人员通过浏览器或脚本上传 Excel 机密数据(负荷/用电量/电价等)。
上传的文件落入 data/uploads/ 目录,由后台脚本解析入库。

安全:
- 需携带 X-API-Key (受 main.py 中间件保护)
- 仅接受 .xlsx 文件
- 文件名 sanitize,防止路径穿越

依赖:
- 需要 python-multipart (requirements.txt 已声明)
- 若未安装,运行时返回 501,不影响其他接口加载
"""
import os
import re
from fastapi import APIRouter, HTTPException, Request
from config.config import BASE_DIR

router = APIRouter()

UPLOAD_DIR = os.path.join(BASE_DIR, "data", "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

# 允许的文件名模式 (防止路径穿越)
SAFE_NAME = re.compile(r'^[\w\u4e00-\u9fa5\-\.]+\.xlsx$')


@router.post("/excel")
async def upload_excel(request: Request):
    """上传机密数据 Excel 文件 (multipart/form-data)

    - 仅接受 .xlsx
    - 文件保存到 data/uploads/
    - 文件名只允许中文/字母/数字/下划线/连字符/点
    """
    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" not in content_type:
        raise HTTPException(
            status_code=400,
            detail="需要 multipart/form-data 请求"
        )

    try:
        from starlette.formparsers import MultiPartParser
    except ImportError:
        raise HTTPException(
            status_code=501,
            detail="服务器未安装 python-multipart,文件上传不可用"
        )

    form = await request.form()
    file = form.get("file")
    if file is None:
        raise HTTPException(status_code=400, detail="未收到文件 (字段名应为 'file')")

    filename = file.filename or ""
    if not filename.lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="仅支持 .xlsx 格式")

    if not SAFE_NAME.match(filename):
        raise HTTPException(status_code=400, detail="文件名包含非法字符")

    # 防止路径穿越 (二次保险)
    safe_name = os.path.basename(filename)
    dest = os.path.join(UPLOAD_DIR, safe_name)

    # 避免覆盖: 同名文件追加时间戳
    if os.path.exists(dest):
        import time
        base, ext = os.path.splitext(safe_name)
        safe_name = f"{base}_{int(time.time())}{ext}"
        dest = os.path.join(UPLOAD_DIR, safe_name)

    content = await file.read()
    with open(dest, "wb") as f:
        f.write(content)

    return {
        "status": "ok",
        "filename": safe_name,
        "size_bytes": len(content),
        "message": f"已保存到 {dest},等待后台解析入库"
    }


@router.get("/list")
def list_uploads():
    """列出已上传的文件"""
    if not os.path.exists(UPLOAD_DIR):
        return {"files": []}
    files = []
    for name in sorted(os.listdir(UPLOAD_DIR)):
        path = os.path.join(UPLOAD_DIR, name)
        if os.path.isfile(path):
            stat = os.stat(path)
            files.append({
                "filename": name,
                "size_kb": round(stat.st_size / 1024, 1),
                "uploaded_at": stat.st_mtime,
            })
    return {"files": files}
