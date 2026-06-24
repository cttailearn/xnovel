"""End-to-end smoke test for the novel module."""
from fastapi.testclient import TestClient
import main
import time
import os

client = TestClient(main.app)

# 1. health
r = client.get("/health")
print("health", r.status_code, r.json()["status"])
assert r.status_code == 200

# 2. upload a sample novel
sample = (
    "第一章 缘起\n\n古有仙人一剑开天,今有少年执剑入江湖。\n"
    "少年名叫林风,自幼父母双亡,与祖父相依为命。\n\n"
    "第二章 初出茅庐\n\n林风十六岁那年,祖父撒手人寰。\n"
    "他背上行囊,踏上了通往青云宗的山路。\n\n"
    "第三章 试炼\n\n青云宗外门试炼开始,林风面对强敌毫不退缩。\n"
    "他挥出一剑,剑光如虹。\n"
).encode("utf-8")
files = {"file": ("sample.txt", sample, "text/plain")}
data = {"title": "烟雨江湖", "author": "测试作者"}
r = client.post("/novels/upload", files=files, data=data)
print("upload", r.status_code, r.json() if r.status_code < 400 else r.text)
assert r.status_code == 201, r.text
novel = r.json()
nid = novel["id"]
assert novel["parse_status"] in ("pending", "parsing", "ready")

# wait for background parse
for _ in range(50):
    r = client.get(f"/novels/{nid}")
    if r.json()["parse_status"] == "ready":
        break
    time.sleep(0.2)
detail = r.json()
print("parse_status=", detail["parse_status"], "chapters=", detail["chapter_count"])
assert detail["parse_status"] == "ready", detail
assert detail["chapter_count"] >= 3

# 3. chapter list
r = client.get(f"/novels/{nid}/chapters")
chapters = r.json()
print("chapter_list len=", len(chapters), [c["title"] for c in chapters])
assert len(chapters) >= 3

# 4. read first chapter
r = client.get(f"/novels/{nid}/chapters/{chapters[0]['id']}")
ch = r.json()
print(
    "chapter[0]:",
    ch["title"],
    "id=",
    ch["id"],
    "prev=",
    ch["prev_id"],
    "next=",
    ch["next_id"],
)
assert ch["prev_id"] is None
assert ch["next_id"] is not None

# 5. edit chapter content
new_content = ch["title"] + "\n\n【编辑后的正文】林风看着远方,心中立下誓言。\n"
r = client.put(
    f"/novels/{nid}/chapters/{ch['id']}/content", json={"content": new_content}
)
print("save status=", r.status_code, "new chapters=", r.json()["chapter_count"])
assert r.status_code == 200

# 6. search
r = client.get(f"/novels/{nid}/search", params={"q": "林风", "limit": 10})
hits = r.json()
print("search chapters=", len(hits), "total matches=", sum(h["match_count"] for h in hits))
assert len(hits) >= 1

# 7. update metadata
r = client.put(f"/novels/{nid}", json={"author": "新作者", "remark": "编辑测试"})
print("update status=", r.status_code, "author=", r.json()["author"])
assert r.status_code == 200
assert r.json()["author"] == "新作者"

# 8. reparse
r = client.post(f"/novels/{nid}/reparse", json={})
print("reparse chapters=", r.json()["chapter_count"])
assert r.status_code == 200

# 9. list
r = client.get("/novels")
print("list count=", len(r.json()))
assert r.status_code == 200

# 10. delete
r = client.delete(f"/novels/{nid}")
print("delete status=", r.status_code)
assert r.status_code == 204
r = client.get(f"/novels/{nid}")
print("after delete", r.status_code)
assert r.status_code == 404

print("SMOKE OK")
