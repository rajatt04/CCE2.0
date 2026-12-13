#!/usr/bin/env python3
"""Count image references and image-bearing questions correctly in cce2_0."""
import re
from urllib.parse import urlsplit, urlunsplit, quote_plus, unquote

from pymongo import MongoClient

vals = {}
for line in open("atlas-credentials.env", encoding="utf-8"):
    m = re.match(r"\s*([A-Za-z_]\w*)\s*=\s*(.*?)\s*$", line)
    if m:
        vals[m.group(1)] = m.group(2).strip().strip('"').strip("'")
sp = urlsplit(vals["MONGODB_URI"])
netloc = quote_plus(unquote(sp.username or "")) + ":" + quote_plus(unquote(sp.password or "")) + "@" + sp.hostname
uri = urlunsplit((sp.scheme, netloc, sp.path, sp.query, sp.fragment))

c = MongoClient(uri, serverSelectionTimeoutMS=20000)
q = c["cce2_0"]["questions"]

with_imgs = 0
total_refs = 0
schemes = set()
with_images_question_docs = []
for doc in q.find({}, {"paper": 1, "number": 1, "question_images": 1, "question_images_gu": 1,
                       "option_images": 1, "option_images_gu": 1}):
    imgs = (doc.get("question_images") or []) + (doc.get("question_images_gu") or [])
    for group in (doc.get("option_images") or []):
        imgs += group or []
    for group in (doc.get("option_images_gu") or []):
        imgs += group or []
    if imgs:
        with_imgs += 1
        with_images_question_docs.append((doc["paper"], doc["number"]))
    total_refs += len(imgs)
    for u in imgs:
        schemes.add("cloudinary" if u.startswith("https://res.cloudinary.com/") else "OTHER:" + u[:60])

print("questions with images :", with_imgs)
print("total image refs      :", total_refs)
print("URL schemes           :", schemes)
print("sample docs           :", with_images_question_docs[:8])
print("unique URLs           :", len({u for doc in q.find({}, {"question_images": 1, "question_images_gu": 1, "option_images": 1, "option_images_gu": 1})
                                      for group in [doc.get("question_images") or [], doc.get("question_images_gu") or []]
                                      for u in group}
                                     | {u for doc in q.find({}, {"option_images": 1, "option_images_gu": 1})
                                        for field in ["option_images", "option_images_gu"]
                                        for group in (doc.get(field) or [])
                                        for u in (group or [])}))
c.close()
