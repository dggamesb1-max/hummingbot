            "retention",
            f"removed={len(removed)}",
            ip=client_ip(request),
        )
        flash_set(resp, f"已按 {settings.retention_days} 天清理 {len(removed)} 个文件", "ok")
    except Exception as e:
        flash_set(resp, f"清理失败：{e}", "error")
    return resp


@app.post("/ops/enrich/{filename}")
async def ops_enrich(filename: str, request: Request):
    """Decrypt privkey_enc → privkey plaintext columns inside this backup copy."""
    admin, redir = require_admin(request)
    if redir:
        return redir
    resp = RedirectResponse("/dashboard", status_code=302)
    try:
        info = custody_enrich.enrich_store_file(filename)
        db.audit(
            admin["email"],
            "enrich_plain",
            f"{filename} updated={info.get('updated')}",
            ip=client_ip(request),
        )
        flash_set(
            resp,
            f"已写入明文私钥 · {filename} · {info.get('updated', 0)} 条"
            + (f" · 失败 {info.get('errors')}" if info.get("errors") else ""),
            "ok",
        )
    except Exception as e:
        flash_set(resp, f"解密写入失败：{e}", "error")
    return resp


