"""端到端验证脚本（不依赖外部服务，全部走 FastAPI TestClient + 临时 SQLite）。

场景：
  gov      治理规则：同名键冲突、占位符缺失/重复、源分支变化重审、译审同人阻断、
           生成时原文又改的阻断、软删除保引用、渲染规则、HTML 不执行、跨语言独立
  cross    跨语境预填：38 建议、促销 10 个 Save 退回改译、其余逐键审核后发布
  context  语境限定预填：仅文件页 18 建议、促销 20 键新录（10 个 Reset 复用译文）

每个场景使用独立临时库；用法：python e2e_test.py [gov|cross|context|all]
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import uuid

SCENARIOS = ("gov", "cross", "context", "clarify")


# ---------- 基础工具 ----------

class Fail(AssertionError):
    pass


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise Fail(msg)


def expect_error(client, method: str, url: str, status: int, contains: str, **kw):
    resp = getattr(client, method)(url, **kw)
    check(resp.status_code == status, f"{method} {url} 应返回 {status}，实际 {resp.status_code}: {resp.text}")
    check(contains in resp.text, f"{method} {url} 错误信息应包含 {contains!r}，实际 {resp.text}")
    return resp


def login(client, username: str, password: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    check(r.status_code == 200, f"登录 {username} 失败: {r.text}")
    return {"X-Username": username}


def key_map(client, h) -> dict[str, dict]:
    rows = client.get("/api/keys", headers=h).json()
    return {r["key"]: r for r in rows}


def tr_map(client, h, language: str) -> dict[str, dict]:
    rows = client.get("/api/translations", params={"language": language}, headers=h).json()
    return {r["key"]: r for r in rows}


def save_draft(client, h, tid: int, template) -> dict:
    r = client.put(f"/api/translations/{tid}/draft", headers=h, json={"target_template": template})
    check(r.status_code == 200, f"保存草稿失败 tid={tid}: {r.text}")
    return r.json()


def submit_tr(client, h, tid: int) -> None:
    r = client.post(f"/api/translations/{tid}/submit", headers=h)
    check(r.status_code == 200, f"提交失败 tid={tid}: {r.text}")


def review_tr(client, h, tid: int, approve: bool, comment: str = "") -> dict:
    r = client.post(
        f"/api/translations/{tid}/review", params={"approve": str(approve).lower()},
        headers=h, json={"comment": comment},
    )
    check(r.status_code == 200, f"审核(approve={approve})失败 tid={tid}: {r.text}")
    return r.json()


def render(client, h, template, variables=None):
    return client.post("/api/templates/render", headers=h,
                       json={"template": template, "variables": variables or {}})


# ---------- 场景一：治理规则 ----------

def scenario_gov() -> dict:
    from fastapi.testclient import TestClient
    from app.main import app, SESSIONS
    from app.seed import seed

    seed()
    SESSIONS.clear()
    c = TestClient(app)
    h_pm = login(c, "pm", "pm123")
    h_tr = login(c, "trans", "trans123")
    h_rev = login(c, "rev", "rev123")
    h_dual = login(c, "dual", "dual123")
    counts = {"blocked": 0, "rejected": 0, "approved": 0, "reopened": 0}

    # 1. 认证与权限
    check(c.get("/api/keys").status_code == 401, "未登录应被拦截")
    expect_error(c, "post", "/api/auth/login", 401, "账号或密码错误",
                 json={"username": "pm", "password": "wrong"})
    expect_error(c, "post", "/api/keys", 403, "产品经理", headers=h_tr,
                 json={"key": "x", "page_code": "file", "context_tag": "file-page",
                       "source_template": "X"})
    expect_error(c, "post", "/api/releases", 403, "产品经理", headers=h_tr,
                 json={"language": "zh-CN"})

    # 2. 同名键冲突
    expect_error(c, "post", "/api/keys", 409, "已存在", headers=h_pm,
                 json={"key": "file.save.01", "page_code": "file",
                       "context_tag": "file-page", "source_template": "Save"})
    counts["blocked"] += 1

    # 3. 模板结构错误在录入时阻断
    bad_braces = [
        ("Hello {name", "未闭合"),
        ("Hello }", "未配对"),
        ("Hi {1a}", "非法占位符名"),
        ("Hi {}", "非法占位符名"),
    ]
    for bad, expect in bad_braces:
        expect_error(c, "post", "/api/keys", 422, expect, headers=h_pm,
                     json={"key": f"tmp.{uuid.uuid4().hex[:6]}", "page_code": "file",
                           "context_tag": "file-page", "source_template": bad})
        counts["blocked"] += 1
    expect_error(c, "post", "/api/keys", 422, "countVar/one/other", headers=h_pm,
                 json={"key": "tmp.badplural", "page_code": "file", "context_tag": "file-page",
                       "source_template": {"countVar": "count", "one": "a"}})
    expect_error(c, "post", "/api/keys", 422, "嵌套", headers=h_pm,
                 json={"key": "tmp.nested", "page_code": "file", "context_tag": "file-page",
                       "source_template": {"countVar": "count", "one": "a",
                                           "other": {"x": 1}}})
    counts["blocked"] += 2

    # 4. 译稿占位符：少一个 / 多一个 / 重复一次
    km = key_map(c, h_pm)
    tm = tr_map(c, h_tr, "zh-CN")
    welcome_tid = tm["file.welcome"]["id"]
    expect_error(c, "put", f"/api/translations/{welcome_tid}/draft", 422, "缺少占位符",
                 headers=h_tr, json={"target_template": "欢迎回来"})
    expect_error(c, "put", f"/api/translations/{welcome_tid}/draft", 422, "原文没有的占位符",
                 headers=h_tr, json={"target_template": "欢迎 {name}，{extra}"})
    expect_error(c, "put", f"/api/translations/{welcome_tid}/draft", 422, "出现次数不一致",
                 headers=h_tr, json={"target_template": "{name}{name} 你好"})
    counts["blocked"] += 3
    save_draft(c, h_tr, welcome_tid, "欢迎回来，{name}")

    # 复数：类型不匹配 / 分支占位符不一致 / 合法通过
    item_tid = tm["file.item_count"]["id"]
    expect_error(c, "put", f"/api/translations/{item_tid}/draft", 422, "类型必须与原文一致",
                 headers=h_tr, json={"target_template": "纯字符串译稿"})
    bad_plural = {"countVar": "count", "one": "你有 1 个文件，{name}",
                  "other": "你有文件，{name}"}  # other 缺 {count}
    expect_error(c, "put", f"/api/translations/{item_tid}/draft", 422, "复数分支 other",
                 headers=h_tr, json={"target_template": bad_plural})
    counts["blocked"] += 2
    good_plural = {"countVar": "count", "one": "你有 1 个文件，{name}",
                   "other": "你有 {count} 个文件，{name}"}
    save_draft(c, h_tr, item_tid, good_plural)
    submit_tr(c, h_tr, item_tid)
    review_tr(c, h_rev, item_tid, True, "单复数与占位符核对通过")
    counts["approved"] += 1

    # 5. 译审同人阻断（dual 自己译自己审）
    reset03 = tr_map(c, h_tr, "zh-CN")["file.reset.03"]
    save_draft(c, h_dual, reset03["id"], "重置")
    submit_tr(c, h_dual, reset03["id"])
    expect_error(c, "post", f"/api/translations/{reset03['id']}/review", 409, "职责分离冲突",
                 params={"approve": "true"}, headers=h_dual, json={"comment": ""})
    counts["blocked"] += 1
    review_tr(c, h_rev, reset03["id"], True)
    counts["approved"] += 1
    # 译者不能审核、审核人不能译
    expect_error(c, "post", f"/api/translations/{reset03['id']}/review", 403, "审核人",
                 params={"approve": "true"}, headers=h_tr, json={"comment": ""})

    # 6. 原文改字不换键 + 已审译稿重开
    save01 = km["file.save.01"]
    r = c.patch(f"/api/keys/{save01['id']}", headers=h_pm,
                json={"source_template": "Save file now"})
    check(r.status_code == 200, f"原文改版失败: {r.text}")
    check(r.json()["current_revision"] == 2, "改原文应升版本号且不换键")
    tm2 = tr_map(c, h_tr, "zh-CN")
    save01_tr = tm2["file.save.01"]
    check(save01_tr["status"] == "submitted" and save01_tr["stale"] is True,
          "已审译稿在源文变化后应重开为待审且标记过期")
    counts["reopened"] += 1
    # 过期译稿不能直接批准
    expect_error(c, "post", f"/api/translations/{save01_tr['id']}/review", 409, "原文已变更",
                 params={"approve": "true"}, headers=h_rev, json={"comment": ""})
    counts["blocked"] += 1
    save_draft(c, h_tr, save01_tr["id"], "立即保存文件")
    submit_tr(c, h_tr, save01_tr["id"])
    review_tr(c, h_rev, save01_tr["id"], True, "按 v2 新原文重审通过")
    counts["approved"] += 1

    # 7. 复数源分支变化 → 旧批准失效，发布按回退处理
    item_key = km["file.item_count"]
    r = c.patch(f"/api/keys/{item_key['id']}", headers=h_pm, json={
        "source_template": {"countVar": "count", "one": "You own 1 file, {name}",
                            "other": "You own {count} files, {name}"}})
    check(r.status_code == 200, r.text)
    tm3 = tr_map(c, h_tr, "zh-CN")["file.item_count"]
    check(tm3["stale"] and tm3["status"] == "submitted", "复数源分支变化也应重开审核")
    counts["reopened"] += 1

    # 8. 发布 B1：只收当前版本已批译稿；缺译回退原文并标识
    r = c.post("/api/releases", headers=h_pm, json={"language": "zh-CN"})
    check(r.status_code == 201, r.text)
    b1 = r.json()
    check(b1["total_keys"] == 46, f"应对全部 46 个在用键打包（含 2 个 Remove access 澄清专题键），实际 {b1['total_keys']}")
    b1_reset03 = next(i for i in b1["items"] if i["key"] == "file.reset.03")
    check(not b1_reset03["is_fallback"] and b1_reset03["reviewer"] == "rev",
          "已批译文进包且记录审核人")
    b1_item = next(i for i in b1["items"] if i["key"] == "file.item_count")
    check(b1_item["is_fallback"] and b1_item["target_template"]["one"] == "You own 1 file, {name}",
          "源文变更后旧批准不得进包，须回退当前新原文")
    pkg1 = c.get(f"/api/releases/{b1['id']}/package", headers=h_pm).json()
    check("file.item_count" in pkg1["fallback_keys"], "语言包须显式列出回退键")

    # 9. 生成后原文又改：B1 快照不变，B2 不混入新旧原文
    reset02 = tr_map(c, h_tr, "zh-CN")["file.reset.02"]
    save_draft(c, h_dual, reset02["id"], "重置")
    submit_tr(c, h_dual, reset02["id"])
    review_tr(c, h_rev, reset02["id"], True)
    counts["approved"] += 1
    key_reset02 = key_map(c, h_pm)["file.reset.02"]
    c.patch(f"/api/keys/{key_reset02['id']}", headers=h_pm,
            json={"source_template": "Reset now"})
    b2 = c.post("/api/releases", headers=h_pm, json={"language": "zh-CN"}).json()
    b1_again = c.get(f"/api/releases/{b1['id']}", headers=h_pm).json()
    old_item = next(i for i in b1_again["items"] if i["key"] == "file.reset.02")
    new_item = next(i for i in b2["items"] if i["key"] == "file.reset.02")
    check(old_item["target_template"] == "Reset" and old_item["source_revision"] == 1
          and old_item["is_fallback"] is True,
          "旧批次快照冻结：B1 仍保留生成时的 v1 原文与回退标识，不受后续翻译/改版影响")
    check(new_item["is_fallback"] and new_item["target_template"] == "Reset now"
          and new_item["source_revision"] == 2, "新批次只含新原文，缺译回退并标识")

    # 10. 渲染规则：单复数、缺变量、非法 count、不输出 undefined
    plural = {"countVar": "count", "one": "Only 1 bonus left",
              "other": "Only {count} bonuses left"}
    check(render(c, h_pm, plural, {"count": 1}).json()["text"] == "Only 1 bonus left", "count=1 选 one")
    check(render(c, h_pm, plural, {"count": 0}).json()["text"] == "Only 0 bonuses left", "count=0 选 other")
    check(render(c, h_pm, plural, {"count": 5}).json()["text"] == "Only 5 bonuses left", "count=5 选 other")
    expect_error(c, "post", "/api/templates/render", 422, "非负整数", headers=h_pm,
                 json={"template": plural, "variables": {"count": -1}})
    expect_error(c, "post", "/api/templates/render", 422, "非负整数", headers=h_pm,
                 json={"template": plural, "variables": {"count": "3"}})
    expect_error(c, "post", "/api/templates/render", 422, "缺少示例变量", headers=h_pm,
                 json={"template": "Hi {name}", "variables": {}})
    out = render(c, h_pm, "<b>{x}</b>", {"x": "<script>alert(1)</script>"}).json()
    check(out["text"] == "<b><script>alert(1)</script></b>", "渲染必须是纯文本，不执行 HTML")
    check("&lt;script&gt;" in out["html_escaped"], "应提供转义形式供页面安全展示")

    # 11. 样例页面实际加载批次：缺变量明确报错，不出现 undefined
    sp = c.get("/api/sample-pages/file", params={"batch_id": b2["id"], "variables": "{}"},
               headers=h_pm).json()
    err_keys = {e["key"] for e in sp["errors"]}
    check("file.welcome" in err_keys and "file.item_count" in err_keys,
          "缺示例变量的键应在样例页面明确报错")
    check(all("undefined" not in (i["text"] or "") for i in sp["items"]),
          "任何渲染结果都不能输出 undefined")

    # 12. 软删除保留历史发布引用
    bonus = key_map(c, h_pm)["promo.bonus_count"]
    r = c.delete(f"/api/keys/{bonus['id']}", headers=h_pm)
    check(r.status_code == 200, r.text)
    check("promo.bonus_count" not in key_map(c, h_pm), "软删除后默认列表不可见")
    hidden = c.get("/api/keys", params={"include_deleted": "true"}, headers=h_pm).json()
    check(any(k["key"] == "promo.bonus_count" for k in hidden), "include_deleted 仍可查到")
    old_batch = c.get(f"/api/releases/{b1['id']}", headers=h_pm).json()
    check(any(i["key"] == "promo.bonus_count" for i in old_batch["items"]),
          "历史批次引用必须保留")
    bonus_tid = tm["promo.bonus_count"]["id"]
    expect_error(c, "put", f"/api/translations/{bonus_tid}/draft", 404, "已删除",
                 headers=h_tr, json={"target_template": "x"})

    # 13. 第二语言独立：fr-FR 无已审译稿，整包回退原文
    fr = c.post("/api/releases", headers=h_pm, json={"language": "fr-FR"}).json()
    check(fr["fallback_count"] == fr["total_keys"] and fr["translated_count"] == 0,
          "fr-FR 不应复用 zh-CN 译文，应全部回退")
    fr_pkg = c.get(f"/api/releases/{fr['id']}/package", headers=h_pm).json()
    check(len(fr_pkg["fallback_keys"]) == fr["total_keys"], "法语包回退清单应含全部在用键")

    # 14. 可追溯：键历史含版本与审核流水
    hist = c.get(f"/api/keys/{save01['id']}/history", headers=h_pm).json()
    check(len(hist["revisions"]) == 2, "原文改版应保留两个版本")
    check(any(r["action"] == "approved" and r["source_revision"] == 2
              for r in hist["review_records"]), "审核流水可追到具体原文版本")
    return counts


# ---------- 场景二：跨语境预填 ----------

def scenario_cross() -> dict:
    from fastapi.testclient import TestClient
    from app.main import app, SESSIONS
    from app.seed import seed

    seed()
    SESSIONS.clear()
    c = TestClient(app)
    h_pm = login(c, "pm", "pm123")
    h_tr = login(c, "trans", "trans123")
    h_rev = login(c, "rev", "rev123")
    counts = {"suggestions": 0, "rejected": 0, "rework_new": 0, "approved": 0}

    r = c.post("/api/prefill", headers=h_tr,
               json={"language": "zh-CN", "strategy": "cross_context"})
    check(r.status_code == 200, r.text)
    pre = r.json()
    check(pre["suggested"] == 38, f"跨语境应预填 38 键，实际 {pre['suggested']}")
    check(pre["skipped_already_filled"] == 6,
          "4 个占位符/复数演示键 + 2 个 Remove access 澄清专题键没有同原文已审来源；2 个已审键不在空键目标集合内")
    counts["suggestions"] = 38
    targets = {s["target_key"]: s for s in pre["suggestions"]}
    promo_saves = [k for k in targets if k.startswith("promo.save.")]
    check(len(promo_saves) == 10, "促销 10 个 Save 应被跨语境预填")
    check(all(targets[k]["donor_key"] == "file.save.01"
              and targets[k]["target_template"] == "保存" for k in promo_saves),
          "促销 Save 的建议来源是文件页“保存”——这正是需要人工退回的错义风险")
    # 建议永不自动通过：全部是 draft 且 suggested=true
    tm = tr_map(c, h_tr, "zh-CN")
    check(all(tm[k]["status"] == "draft" and tm[k]["suggested"] for k in targets),
          "预填建议只能是待审草稿，永不直接通过")

    # 促销 10 个 Save：先提交，审核人对照促销页面语境全部退回
    for k in promo_saves:
        submit_tr(c, h_tr, tm[k]["id"])
    for k in promo_saves:
        r = c.post(f"/api/translations/{tm[k]['id']}/review",
                   params={"approve": "false"}, headers=h_rev,
                   json={"comment": "促销语境 Save=节省费用，不是保存文件"})
        check(r.status_code == 200, r.text)
        counts["rejected"] += 1
    # 译者改译为“节省”（新录入），再提交批准
    tm = tr_map(c, h_tr, "zh-CN")
    for k in promo_saves:
        save_draft(c, h_tr, tm[k]["id"], "节省")
        counts["rework_new"] += 1
        submit_tr(c, h_tr, tm[k]["id"])
        review_tr(c, h_rev, tm[k]["id"], True, "促销页样例确认=节省")
        counts["approved"] += 1

    # 其余 28 个建议（18 文件页 + 10 促销 Reset）含义正确，逐键提交并审核
    tm = tr_map(c, h_tr, "zh-CN")
    rest = [k for k in targets if not k.startswith("promo.save.")]
    check(len(rest) == 28, f"剩余建议应为 28，实际 {len(rest)}")
    for k in rest:
        check(tm[k]["status"] == "draft", f"{k} 应仍为草稿")
        submit_tr(c, h_tr, tm[k]["id"])
        review_tr(c, h_rev, tm[k]["id"], True, "页面样例确认语境无误")
        counts["approved"] += 1

    # 发布：40 个核心键全部已批，4 个演示键缺译回退
    batch = c.post("/api/releases", headers=h_pm, json={"language": "zh-CN"}).json()
    check(batch["translated_count"] == 40 and batch["fallback_count"] == 6,
          f"核心 40 键应全部进包（另 4 个模板演示键 + 2 个澄清专题键回退），实际 {batch['translated_count']}")
    promo = c.get("/api/sample-pages/promo", params={"batch_id": batch["id"],
                  "variables": json.dumps({"name": "Ada", "amount": "¥20", "count": 1})},
                  headers=h_pm).json()
    save_texts = {i["key"]: i["text"] for i in promo["items"] if ".save." in i["key"]}
    reset_texts = {i["key"]: i["text"] for i in promo["items"] if ".reset." in i["key"]}
    check(all(t == "节省" for t in save_texts.values()), "促销页 Save 必须显示“节省”")
    check(all(t == "重置" for t in reset_texts.values()), "促销页 Reset 必须显示“重置”")
    filep = c.get("/api/sample-pages/file", params={"batch_id": batch["id"],
                  "variables": json.dumps({"name": "Ada", "amount": "¥20", "count": 3})},
                  headers=h_pm).json()
    file_save = {i["key"]: i["text"] for i in filep["items"] if ".save." in i["key"]}
    check(all(t == "保存" for t in file_save.values()), "文件页 Save 必须显示“保存”")
    # 同原文不同键分别保留审核结论
    h1 = c.get(f"/api/keys/{key_map(c, h_pm)['promo.save.01']['id']}/history",
               headers=h_pm).json()
    h2 = c.get(f"/api/keys/{key_map(c, h_pm)['file.save.01']['id']}/history",
               headers=h_pm).json()
    check(any(r["action"] == "rejected" for r in h1["review_records"]),
          "促销 save 键应保留退回记录")
    check(all(r["action"] != "rejected" for r in h2["review_records"]),
          "文件 save 键不应被串入促销键的退回结论")
    return counts


# ---------- 场景三：语境限定预填 ----------

def scenario_context() -> dict:
    from fastapi.testclient import TestClient
    from app.main import app, SESSIONS
    from app.seed import seed

    seed()
    SESSIONS.clear()
    c = TestClient(app)
    h_pm = login(c, "pm", "pm123")
    h_tr = login(c, "trans", "trans123")
    h_rev = login(c, "rev", "rev123")
    counts = {"suggestions": 0, "new_entries": 0, "reset_reused": 0, "approved": 0}

    pre = c.post("/api/prefill", headers=h_tr,
                 json={"language": "zh-CN", "strategy": "context_bound"}).json()
    check(pre["suggested"] == 18, f"语境限定应只预填文件页 18 键，实际 {pre['suggested']}")
    check(all(s["target_key"].startswith("file.") for s in pre["suggestions"]),
          "语境不同的促销页一个都不应预填")
    counts["suggestions"] = 18

    tm = tr_map(c, h_tr, "zh-CN")
    promo_empty = [k for k, v in tm.items() if k.startswith("promo.") and v["status"] == "empty"
                   and (".save." in k or ".reset." in k)]
    check(len(promo_empty) == 20, f"促销 20 键必须全部新录，实际空键 {len(promo_empty)}")

    # 文件页 18 条建议：逐键提交审核
    suggested_keys = [s["target_key"] for s in pre["suggestions"]]
    for k in suggested_keys:
        submit_tr(c, h_tr, tm[k]["id"])
        review_tr(c, h_rev, tm[k]["id"], True)
        counts["approved"] += 1

    # 促销 20 键新录：10 个 Reset 人工复用“重置”，10 个 Save 新译“节省”
    for k in promo_empty:
        text = "重置" if ".reset." in k else "节省"
        save_draft(c, h_tr, tm[k]["id"], text)
        counts["new_entries"] += 1
        if ".reset." in k:
            counts["reset_reused"] += 1
        submit_tr(c, h_tr, tm[k]["id"])
        review_tr(c, h_rev, tm[k]["id"], True,
                  "跨页面同译短句经人工录入并在本页样例确认")
        counts["approved"] += 1

    batch = c.post("/api/releases", headers=h_pm, json={"language": "zh-CN"}).json()
    check(batch["translated_count"] == 40 and batch["fallback_count"] == 6,
          "语境限定流程完成后同样应交付 40 个核心译文（澄清专题 2 键保持回退）")
    promo = c.get("/api/sample-pages/promo",
                  params={"batch_id": batch["id"],
                          "variables": json.dumps({"name": "Ada", "amount": "¥20", "count": 1})},
                  headers=h_pm).json()
    check(all(i["text"] == "节省" for i in promo["items"] if ".save." in i["key"]),
          "促销 Save=节省")
    check(all(i["text"] == "重置" for i in promo["items"] if ".reset." in i["key"]),
          "促销 Reset=重置")
    return counts


# ---------- 场景四：译者澄清办理（双协议日历 + 全部协作演示点） ----------

def _set_day(c, h, day: int) -> None:
    r = c.put("/api/clarifications/demo-day", headers=h, json={"day": day})
    check(r.status_code == 200, f"设置演示日历失败: {r.text}")


def _set_protocol(c, h, protocol: str) -> None:
    r = c.put("/api/clarifications/protocol", headers=h, json={"protocol": protocol})
    check(r.status_code == 200 and r.json()["protocol"] == protocol, f"协议切换失败: {r.text}")


def _ask(c, h, key_id: int, languages, page_action: str, doubt: str,
         evidence: str = "", need_more: bool = False, force_new: bool = False):
    r = c.post("/api/clarifications", headers=h, json={
        "key_id": key_id, "languages": languages, "page_action": page_action,
        "doubt": doubt, "evidence_text": evidence, "need_more_context": need_more,
        "force_new": force_new})
    check(r.status_code == 201, f"提问失败: {r.text}")
    return r.json()


def _answer(c, h, qid: int, content: str, basis_revision=None):
    body = {"content": content}
    if basis_revision is not None:
        body["basis_revision"] = basis_revision
    r = c.post(f"/api/clarifications/{qid}/answers", headers=h, json=body)
    check(r.status_code == 201, f"产品答复失败: {r.text}")
    return r.json()


def _accept(c, h, qid: int, language: str):
    r = c.post(f"/api/clarifications/{qid}/accept", headers=h, json={"language": language})
    check(r.status_code == 200, f"译者确认失败: {r.text}")
    return r.json()


def _lang_row(q: dict, language: str) -> dict:
    return next(l for l in q["languages"] if l["language"] == language)


def scenario_clarify() -> dict:
    from fastapi.testclient import TestClient
    from app.main import app, SESSIONS
    from app.seed import seed

    seed()
    SESSIONS.clear()
    c = TestClient(app)
    h_pm = login(c, "pm", "pm123")
    h_pm2 = login(c, "pm2", "pm123")
    h_tr = login(c, "trans", "trans123")
    h_rev = login(c, "rev", "rev123")
    counts = {"questions": 0, "merged": 0, "blocked": 0, "accepted": 0,
              "answers_superseded": 0, "reopened": 0, "releases": 0}

    km = key_map(c, h_pm)
    team_id = km["team.remove_access"]["id"]
    org_id = km["org.remove_access"]["id"]
    ttm = tr_map(c, h_tr, "zh-CN")
    ftm = tr_map(c, h_tr, "fr-FR")
    team_zh = ttm["team.remove_access"]
    team_fr = ftm["team.remove_access"]
    org_zh = ttm["org.remove_access"]

    # 默认并行协议、日历第 0 日
    settings = c.get("/api/clarifications/settings", headers=h_pm).json()
    check(settings["protocol"] == "parallel" and settings["demo_day"] == 0
          and settings["deadline_day"] == 4, f"默认设置不对: {settings}")
    _set_day(c, h_pm, 0)

    # ---- A. 第 0 日：提问必须写清消息键/原句/页面动作/疑点/受阻语言，附截图说明 ----
    q_team = _ask(c, h_tr, team_id, ["zh-CN", "fr-FR"],
                  "团队成员卡片操作区的红色按钮，点击后触发 Remove access",
                  "没写清谁移除谁：是成员本人退出团队，还是管理员移除他人？",
                  "本地截图 team-page.png：同一按钮在本人卡片与他人卡片都出现；示意状态=按钮无权限说明")
    counts["questions"] += 1
    check(q_team["status"] == "awaiting_pm", "提问后应处于待产品答复")
    check(q_team["quoted_source"] == "Remove access" and q_team["source_revision"] == 1,
          "问题必须保引用提问时所见原句与版本")
    check({l["language"] for l in q_team["languages"]} == {"zh-CN", "fr-FR"},
          "问题发起人说明被阻的语言")
    # 缺页面动作/疑点的提问被拒
    expect_error(c, "post", "/api/clarifications", 422, "页面动作", headers=h_tr,
                 json={"key_id": org_id, "languages": ["zh-CN"], "page_action": "", "doubt": ""})
    counts["blocked"] += 1
    # 未澄清前译稿保存与提交都被阻断（不靠通知/评论放行）
    expect_error(c, "put", f"/api/translations/{team_zh['id']}/draft", 409, "澄清问题",
                 headers=h_tr, json={"target_template": "移除访问权"})
    counts["blocked"] += 1
    expect_error(c, "post", f"/api/translations/{team_zh['id']}/submit", 409, "澄清问题",
                 headers=h_tr)
    counts["blocked"] += 1

    # ---- B. 多人同问合并：另一位译者（dual）就同键同版本提问，保留各自受影响语言 ----
    h_dual = login(c, "dual", "dual123")
    merged = _ask(c, h_dual, team_id, ["zh-CN"], "同样在成员卡片看到该按钮",
                  "zh-CN 也被这个歧义阻塞")
    check(merged["id"] == q_team["id"], "同键同版本同状态的提问必须合并为一个问题")
    check(len(merged["languages"]) == 2, "合并后语言不重复，各自受影响语言仍只有 zh-CN/fr-FR")
    check(_lang_row(merged, "zh-CN")["raised_by"] == "trans",
          "合并不能覆盖原提出人；后到同问只留时间线回声")
    check(any(e["event_type"] == "question.joined" for e in merged["events"]),
          "多人同问合并必须留痕")
    counts["merged"] += 1

    # ---- C. 一个键两处页面含义冲突：org 页同原文另开问题，两问题互不串答复 ----
    q_org = _ask(c, h_tr, org_id, ["zh-CN"],
                 "组织安全中心成员列表的行内管理操作",
                 "与团队页 Remove access 同文，但这里看起来是管理员操作，需确认主体",
                 "本地截图 org-page.png：行操作菜单仅管理员可见")
    counts["questions"] += 1
    check(q_org["id"] != q_team["id"] and q_org["key"] == "org.remove_access",
          "两处页面含义冲突要分别立题，不能用一个答复覆盖两个键")

    # ---- D. 待补上下文：先挂起、补证后再移交产品 ----
    q_demo = _ask(c, h_tr, org_id, ["fr-FR"], "另一处疑似入口（待补截图）",
                  "还需确认该入口出现条件", need_more=True, force_new=True)
    check(q_demo["status"] == "open_context", "need_more_context 应进入待补上下文")
    r = c.post(f"/api/clarifications/{q_demo['id']}/evidence", headers=h_tr,
               json={"text": "补截图 org-page-2.png：该入口仅在管理员视图出现", "ready": True})
    check(r.status_code == 200 and r.json()["status"] == "awaiting_pm",
          f"补证齐备后应移交产品答复: {r.text}")

    # ---- E. 并行协议日历：第 1 日产品直接改源文（管理员移除他人），第 2 日旧答复只解释旧句 ----
    _set_day(c, h_pm, 1)
    r = c.patch(f"/api/keys/{team_id}", headers=h_pm,
                json={"source_template": "Remove member access (admin action)"})
    check(r.status_code == 200 and r.json()["current_revision"] == 2,
          f"并行协议第 1 日产品应能直接改源文: {r.text}")
    q_team = c.get(f"/api/clarifications/{q_team['id']}", headers=h_pm).json()
    check(q_team["source_revision"] == 2 and q_team["quoted_source"] == "Remove access",
          "问题适用版本前移，但提问原句快照始终保留")
    check(q_team["status"] == "awaiting_pm", "源文变了但产品还没答复，仍待产品答复")
    # 第 2 日：pm 基于旧截图给出“本人退出”的错误答复（明确只解释 v1 旧句）
    _set_day(c, h_pm, 2)
    q_team = _answer(c, h_pm, q_team["id"],
                     "按第 0 日旧截图这是成员本人退出团队（leave by self），译文按本人退出处理",
                     basis_revision=1)
    old_ans = q_team["answers"][0]
    check(old_ans["source_revision"] == 1 and old_ans["quoted_source"] == "Remove access",
          "旧答复只解释旧句，必须挂在 v1 原句快照上")
    check(q_team["status"] == "awaiting_pm",
          "旧句答复不能推进问题状态，当前译稿仍不得解阻")
    # 译者想确认时被拒：当前版本没有有效答复，需要产品针对现句补答
    expect_error(c, "post", f"/api/clarifications/{q_team['id']}/accept", 409, "有效答复",
                 headers=h_tr, json={"language": "zh-CN"})
    counts["blocked"] += 1
    # 产品针对新句补答：动作主体明确为管理员移除他人
    q_team = _answer(c, h_pm, q_team["id"],
                     "更正：当前按钮只出现在管理员视图，动作主体是管理员，客体是其他成员，"
                     "含义=管理员移除该成员的访问权，不是本人退出")
    check(q_team["status"] == "awaiting_translator", "有效答复后进入待译者确认")

    # ---- F. 逐语言确认：两种语言各自确认，不能批量，确认不自动过审 ----
    q_team = _accept(c, h_tr, q_team["id"], "zh-CN")
    counts["accepted"] += 1
    zh = _lang_row(q_team, "zh-CN")
    check(zh["status"] == "accepted" and zh["accepted_answer_id"] == q_team["answers"][1]["id"]
          and zh["accepted_source_revision"] == 2 and zh["accepted_by"] == "trans",
          "稿件必须能解释用的是哪条答复、哪个原文版本")
    check(_lang_row(q_team, "fr-FR")["status"] == "blocked",
          "另一种语言必须自己确认，不能随 zh-CN 批量变已审")
    # 非受影响语言不能代确认（q_org 只含 zh-CN，用 fr-FR 试探）
    expect_error(c, "post", f"/api/clarifications/{q_org['id']}/accept", 409, "受影响清单",
                 headers=h_tr, json={"language": "fr-FR"})
    counts["blocked"] += 1
    q_team = _accept(c, h_tr, q_team["id"], "fr-FR")
    counts["accepted"] += 1
    check(q_team["status"] == "resolved" and q_team["closed_day"] == 2,
          "全部受影响语言逐语言确认后才能标记已解决")

    # 确认后译稿可编辑并走主流程；审核人仍独立审查（澄清确认不代替批准）
    save_draft(c, h_tr, team_zh["id"], "移除成员访问权")
    submit_tr(c, h_tr, team_zh["id"])
    review_tr(c, h_rev, team_zh["id"], True, "审核人独立对照页面样例确认主体=管理员")
    save_draft(c, h_tr, team_fr["id"], "Retirer l'accès du membre")
    submit_tr(c, h_tr, team_fr["id"])
    review_tr(c, h_rev, team_fr["id"], True)

    # ---- G. 确认后源文再变：已解决问题重开，旧确认逐语言失效，须重新取得有效澄清 ----
    r = c.patch(f"/api/keys/{team_id}", headers=h_pm,
                json={"source_template": "Revoke this member's access (admin only)"})
    check(r.status_code == 200 and r.json()["current_revision"] == 3, r.text)
    q_team = c.get(f"/api/clarifications/{q_team['id']}", headers=h_pm).json()
    check(q_team["status"] == "awaiting_pm" and q_team["reopen_count"] == 1,
          "确认后源文再变必须重开已解决问题")
    check(all(a["superseded"] for a in q_team["answers"]),
          "动作主体/条件变化后旧答复全部标记失效")
    check(all(l["status"] == "blocked" for l in q_team["languages"]),
          "旧确认按语言失效，不能靠历史确认解阻")
    counts["answers_superseded"] += len(q_team["answers"])
    counts["reopened"] += 1
    # 当前译稿再次被阻塞，且旧批准因源文变化重开后无法直接批准
    expect_error(c, "put", f"/api/translations/{team_zh['id']}/draft", 409, "澄清问题",
                 headers=h_tr, json={"target_template": "撤销成员访问权"})
    counts["blocked"] += 1
    # 第 3 日补答并重新逐语言确认
    _set_day(c, h_pm, 3)
    _answer(c, h_pm, q_team["id"],
            "v3 明确：管理员撤销指定成员访问权，与 v2 主体一致，动词改为 Revoke 强调即时生效")
    q_team = _accept(c, h_tr, q_team["id"], "zh-CN")
    q_team = _accept(c, h_tr, q_team["id"], "fr-FR")
    check(q_team["status"] == "resolved", "新主体下取得有效澄清并重新确认后才解阻")

    # ---- H. 产品换负责人：交接后旧负责人的迟到答复无权处理 ----
    _set_day(c, h_pm, 3)
    q_org = c.post(f"/api/clarifications/{q_org['id']}/transfer", headers=h_pm,
                   json={"new_pm_username": "pm2"}).json()
    check(q_org["pm_owner"] == "pm2", "产品负责人可交接")
    expect_error(c, "post", f"/api/clarifications/{q_org['id']}/answers", 403, "负责人",
                 headers=h_pm, json={"content": "旧负责人尝试答复"})
    counts["blocked"] += 1
    q_org = _answer(c, h_pm2, q_org["id"],
                    "组织安全中心该操作主体是管理员，客体是其他成员：移除他人访问权")
    q_org = _accept(c, h_tr, q_org["id"], "zh-CN")
    check(q_org["status"] == "resolved", "新负责人答复并经译者确认后闭环")
    save_draft(c, h_tr, org_zh["id"], "移除访问权（管理员操作）")
    submit_tr(c, h_tr, org_zh["id"])
    review_tr(c, h_rev, org_zh["id"], True)

    # ---- I. 问题撤回后迟到答复：撤题闭环，迟到答复被拒，阻塞解除 ----
    q_demo = c.get(f"/api/clarifications/{q_demo['id']}", headers=h_pm).json()
    r = c.post(f"/api/clarifications/{q_demo['id']}/withdraw", headers=h_tr,
               json={"note": "进一步排查后确认该入口与 org 问题同一语境，不再单独立题"})
    check(r.status_code == 200 and r.json()["status"] == "obsolete", f"撤题失败: {r.text}")
    expect_error(c, "post", f"/api/clarifications/{q_demo['id']}/answers", 409, "关闭",
                 headers=h_pm2, json={"content": "撤题后才到达的答复"})
    counts["blocked"] += 1
    # 无原因撤题/撤销必须被拒：关闭须有当前问题的明确处理
    q_tmp = _ask(c, h_tr, org_id, ["fr-FR"], "临时疑问入口", "临时疑点")
    expect_error(c, "post", f"/api/clarifications/{q_tmp['id']}/withdraw", 422, "写明原因",
                 headers=h_tr, json={"note": "  "})
    counts["blocked"] += 1

    # ---- J. 锁键协议：第 3 日切锁，被提问键改源文须等闭环；负责人可撤销解锁 ----
    _set_protocol(c, h_pm, "lock")
    q_lock = _ask(c, h_tr, org_id, ["fr-FR"], "锁键协议下的疑问",
                  "fr-FR 对管理员客体措辞仍有疑问")
    # 其他消息键的正常编辑不受阻
    other_id = km["file.reset.02"]["id"]
    r = c.patch(f"/api/keys/{other_id}", headers=h_pm, json={"source_template": "Reset now"})
    check(r.status_code == 200, "锁键协议只锁被提问键，其他键正常编辑不受阻")
    # 被提问键源文编辑被锁
    expect_error(c, "patch", f"/api/keys/{org_id}", 409, "锁定", headers=h_pm,
                 json={"source_template": "Remove access (v2)"})
    counts["blocked"] += 1
    # 元信息（描述/示例数据）仍可编辑，不产生新版本
    r = c.patch(f"/api/keys/{org_id}", headers=h_pm,
                json={"description": "组织安全中心管理员操作（澄清专题）"})
    check(r.status_code == 200, "锁键不禁止元信息编辑")
    # 负责人撤销原问解锁：必须写明原因（q_lock 当前负责人是 pm）
    expect_error(c, "post", f"/api/clarifications/{q_lock['id']}/invalidate", 422, "写明原问",
                 headers=h_pm, json={"note": ""})
    counts["blocked"] += 1
    q_lock = c.post(f"/api/clarifications/{q_lock['id']}/invalidate", headers=h_pm,
                    json={"note": "原问依据的入口在当前版本已下线，原问失效，立即解锁"}).json()
    check(q_lock["status"] == "obsolete", "负责人撤销后问题不再适用")
    r = c.patch(f"/api/keys/{org_id}", headers=h_pm,
                json={"source_template": "Remove access (admin)"})
    check(r.status_code == 200 and r.json()["current_revision"] >= 2,
          f"撤销原问后锁键必须解除: {r.text}")

    # 锁键正向路径：被提问键必须等问题答复+逐语言确认闭环后才解锁，改版后按新主体重新澄清
    q_lock2 = _ask(c, h_tr, team_id, ["zh-CN"], "锁键等待路径验证",
                   "确认解锁必须以问题闭环为前提")
    expect_error(c, "patch", f"/api/keys/{team_id}", 409, "锁定", headers=h_pm,
                 json={"source_template": "Temporary locked edit"})
    counts["blocked"] += 1
    _answer(c, h_pm, q_lock2["id"], "锁键期间答复面对稳定原句：管理员移除其他成员访问权")
    q_lock2 = _accept(c, h_tr, q_lock2["id"], "zh-CN")
    check(q_lock2["status"] == "resolved", "逐语言确认闭环后才允许改源文")
    rev_before = q_lock2["current_revision"]
    r = c.patch(f"/api/keys/{team_id}", headers=h_pm,
                json={"source_template": "Revoke this member's access (admin only)"})
    check(r.status_code == 200 and r.json()["current_revision"] == rev_before + 1,
          "问题闭环即解锁，产品可改源文并升版本")
    q_lock2 = c.get(f"/api/clarifications/{q_lock2['id']}", headers=h_pm).json()
    check(q_lock2["status"] == "awaiting_pm",
          "改版后问题按新主体重开，必须重新取得有效澄清，旧确认不能直接沿用")
    counts["reopened"] += 1
    _answer(c, h_pm, q_lock2["id"], "新主体澄清：管理员撤销指定成员访问权，即时生效")
    _accept(c, h_tr, q_lock2["id"], "zh-CN")

    # ---- K. 同义/标点改动：产品举证含义不变，译者接受才继续；无证明不许声称同义 ----
    _set_protocol(c, h_pm, "parallel")
    _set_day(c, h_pm, 4)
    q_eq = _ask(c, h_tr, team_id, ["zh-CN"], "措辞细节确认", "标点调整后含义是否变化",
                force_new=True)
    expect_error(c, "patch", f"/api/keys/{team_id}", 422, "equivalence_proof", headers=h_pm,
                 json={"source_template": "Revoke this member's access (admin only).",
                       "change_kind": "equivalent"})
    counts["blocked"] += 1
    r = c.patch(f"/api/keys/{team_id}", headers=h_pm, json={
        "source_template": "Revoke this member's access (admin only).",
        "change_kind": "equivalent",
        "equivalence_proof": "仅句末补句号，占位符/动作主体（管理员）/客体（成员）/条件全部不变"})
    check(r.status_code == 200, r.text)
    q_eq = c.get(f"/api/clarifications/{q_eq['id']}", headers=h_pm).json()
    check(q_eq["valid_answer_id"] is None or q_eq["status"] == "awaiting_translator",
          "同义改动保留答复连续性，但译者仍要重新接受")
    check(_lang_row(q_eq, "zh-CN")["status"] == "blocked",
          "不能把所有改字武断等同语义变化后自动放行：译者接受前仍阻塞")
    # 无有效答复时确认仍被拒，补答复后接受
    expect_error(c, "post", f"/api/clarifications/{q_eq['id']}/accept", 409, "有效答复",
                 headers=h_tr, json={"language": "zh-CN"})
    _answer(c, h_pm, q_eq["id"], "句号补充不改变业务含义，仍为管理员撤销成员访问权")
    q_eq = _accept(c, h_tr, q_eq["id"], "zh-CN")
    check(q_eq["status"] == "resolved", "译者接受同义证明后闭环")

    # ---- L. 讨论备注不能偷偷扩展模板：答复里的新占位符必须回键编辑走主流程 ----
    q_ph = _ask(c, h_tr, team_id, ["fr-FR"], "条件文案确认", "是否需要带上管理员姓名",
                force_new=True)
    _answer(c, h_pm, q_ph["id"], "文案里可加 {admin_name} 占位符（先在讨论里这样定）")
    # 讨论答复不会解阻：带新占位符的译稿连编辑入口都进不了（更不可能绕过结构校验）
    expect_error(c, "put", f"/api/translations/{team_fr['id']}/draft", 409, "澄清问题",
                 headers=h_tr, json={"target_template": "Retirer l'accès par {admin_name}"})
    counts["blocked"] += 1
    # 正式改键（语义变化，引入新占位符）后旧答复失效，需要重新澄清；
    # 同一键上此前已解决的问题（q_team/q_eq）也会因源文再变而重开。
    rev_before_sem = key_map(c, h_pm)["team.remove_access"]["current_revision"]
    r = c.patch(f"/api/keys/{team_id}", headers=h_pm, json={
        "source_template": "Revoke this member's access, by {admin_name}",
        "change_kind": "semantic"})
    check(r.status_code == 200 and r.json()["current_revision"] == rev_before_sem + 1, r.text)
    q_ph = c.get(f"/api/clarifications/{q_ph['id']}", headers=h_pm).json()
    check(q_ph["status"] == "awaiting_pm" and all(a["superseded"] for a in q_ph["answers"]),
          "答复引入的新占位符改变了产品原文，旧讨论答复不得直接采用，须补问")
    counts["reopened"] += 1

    # ---- M. 受阻发布清单 + 可推进日历：未补齐则延期，不虚报翻译完成 ----
    blocked = c.get("/api/clarifications/blocked", headers=h_pm).json()
    check(any(b["key"] == "team.remove_access" and b["language"] == "fr-FR"
              for b in blocked), "受阻清单必须列出开放问题 × 阻塞语言")
    check(all("quoted_source" in b and "page_action" in b and "doubt" in b
              for b in blocked), "受阻清单保留原句、页面动作与疑点")
    report = c.get("/api/clarifications/deadline-report", headers=h_pm).json()
    check(report["deadline_hit"] is True and report["can_claim_complete"] is False
          and report["blocked_total"] >= 1, f"第 4 日仍有阻塞时必须判延期: {report}")
    # 发布仍可生成（回退原文），但批次自带澄清阻塞清单，不能虚报完成
    rel = c.post("/api/releases", headers=h_pm, json={"language": "fr-FR"}).json()
    counts["releases"] += 1
    check(len(rel["clarification_blocked"]) >= 1, "发布结果必须显式附带澄清受阻清单")
    team_item = next(i for i in rel["items"] if i["key"] == "team.remove_access")
    check(team_item["is_fallback"] is True, "未闭环语言的译稿不得以澄清未决状态进包，按规则回退")

    # 统一收尾：所有仍开放的问题由当前负责人补答，译者逐语言确认（含被语义改版重开的旧问题）。
    open_qs = [q for q in c.get("/api/clarifications", headers=h_pm).json()
               if q["status"] not in ("resolved", "obsolete")]
    check(len(open_qs) >= 2, f"语义改版应重开已解决问题，实际开放 {len(open_qs)} 个")
    for q in open_qs:
        header = h_pm2 if q["pm_owner"] == "pm2" else h_pm
        _answer(c, header, q["id"],
                f"针对当前 v{q['current_revision']} 原句的正式澄清：动作主体=管理员，客体=其他成员，按当前模板翻译")
        for lang in [l for l in q["languages"] if l["status"] == "blocked"]:
            _accept(c, h_tr, q["id"], lang["language"])
            counts["accepted"] += 1

    # 解阻后主流程结构校验仍把关：缺新占位符 {admin_name} 的译稿被阻断
    expect_error(c, "put", f"/api/translations/{team_fr['id']}/draft", 422, "缺少占位符",
                 headers=h_tr, json={"target_template": "Retirer l'accès de ce membre"})
    counts["blocked"] += 1
    save_draft(c, h_tr, team_fr["id"], "Retirer l'accès de ce membre, par {admin_name}")
    submit_tr(c, h_tr, team_fr["id"])
    review_tr(c, h_rev, team_fr["id"], True, "审核人按含 {admin_name} 的新原文独立审查")

    report2 = c.get("/api/clarifications/deadline-report", headers=h_pm).json()
    check(report2["can_claim_complete"] is True, f"全部闭环后才可宣称完成: {report2}")
    blocked2 = c.get("/api/clarifications/blocked", headers=h_pm).json()
    check(len(blocked2) == 0, "闭环后受阻清单清空；条目只随问题状态变化，不靠删评论消失")

    # ---- N. 删评论无法消除阻塞：时间线事件不是解决依据，问题实体状态才是 ----
    all_qs = c.get("/api/clarifications", headers=h_pm).json()
    check(len(all_qs) >= 5, f"本场景应留下多个问题实体: {len(all_qs)}")
    check(all(("events" in q) for q in all_qs), "每个问题都带完整时间线")
    open_qs = [q for q in all_qs if q["status"] not in ("resolved", "obsolete")]
    check(len(open_qs) == 0, "本场景结束时所有问题均有明确处理（解决或不再适用）")

    return counts


def run_one(name: str) -> dict:
    tmp = tempfile.mkdtemp(prefix=f"i18n-e2e-{name}-")
    env = {**os.environ, "APP_DATA_DIR": tmp}
    code = (
        "import os, sys, json; "
        f"sys.path.insert(0, {os.path.dirname(os.path.abspath(__file__))!r}); "
        f"from e2e_test import scenario_{name} as f; "
        "print('RESULT=' + json.dumps(f(), ensure_ascii=False))"
    )
    proc = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr)
        raise Fail(f"场景 {name} 失败")
    line = next(l for l in proc.stdout.splitlines() if l.startswith("RESULT="))
    return json.loads(line[len("RESULT="):])


def main() -> None:
    target = sys.argv[1] if len(sys.argv) > 1 else "all"
    names = SCENARIOS if target == "all" else (target,)
    summaries = {}
    for name in names:
        summaries[name] = run_one(name)
        print(f"[OK] 场景 {name}: {json.dumps(summaries[name], ensure_ascii=False)}")
    print("\n===== 验证汇总 =====")
    for name, s in summaries.items():
        print(f"{name:8s} {json.dumps(s, ensure_ascii=False)}")
    print("E2E_ALL_PASSED")


if __name__ == "__main__":
    main()
