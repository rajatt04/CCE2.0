#!/usr/bin/env python3
"""Read-only verification of the cce2_0 MongoDB import."""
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
db = c["cce2_0"]
q = db["questions"]
p = db["papers"]

print("DB:", db.name, "| collections:", sorted(db.list_collection_names()))
print("\n--- indexes: questions ---")
for name, info in q.index_information().items():
    print(" ", name, info.get("key"), "UNIQUE" if info.get("unique") else "")
print("--- indexes: papers ---")
for name, info in p.index_information().items():
    print(" ", name, info.get("key"), "UNIQUE" if info.get("unique") else "")

print("\n--- section counts ---")
for row in q.aggregate([{"$group": {"_id": "$section", "n": {"$sum": 1}}}, {"$sort": {"_id": 1}}]):
    print(" ", row["_id"], row["n"])

print("\n--- images ---")
with_imgs = q.count_documents({"$or": [
    {"question_images.0": {"$exists": True}},
    {"question_images_gu.0": {"$exists": True}},
    {"option_images.0.0": {"$exists": True}},
    {"option_images_gu.0.0": {"$exists": True}},
]})
print(" questions with images:", with_imgs)
s = q.find_one({"paper": 1, "number": 67})
print(" P1 Q67 question_images:", s["question_images"])
print(" P1 Q67 option_images[0]:", s["option_images"][0])
print(" P1 Q67 gu stem image:", s["question_images_gu"][:1])
print(" P1 Q67 gu option A image:", s["option_images_gu"][0][:1])

bad = list(q.find({"$or": [
    {"question_images": {"$elemMatch": {"$not": {"$regex": "^https://res.cloudinary.com/"}}}},
    {"question_images_gu": {"$elemMatch": {"$not": {"$regex": "^https://res.cloudinary.com/"}}}},
    {"option_images": {"$elemMatch": {"$elemMatch": {"$not": {"$regex": "^https://res.cloudinary.com/"}}}}},
    {"option_images_gu": {"$elemMatch": {"$elemMatch": {"$not": {"$regex": "^https://res.cloudinary.com/"}}}}},
]}).limit(5))
print(" docs with non-Cloudinary image paths:", len(bad))

print("\n--- language sets ---")
for row in q.aggregate([{"$group": {"_id": "$languages", "n": {"$sum": 1}}}, {"$sort": {"_id": 1}}]):
    print(" ", row["_id"], row["n"])

print("\n--- flags ---")
print(" answer_mismatch:", q.count_documents({"answer_mismatch": True}))
print(" ignored:", q.count_documents({"status": "ignored"}))
per = list(q.aggregate([{"$group": {"_id": "$paper", "n": {"$sum": 1}}}, {"$sort": {"_id": 1}}]))
print(" papers:", len(per), "| all == 150:", all(r["n"] == 150 for r in per))

print("\n--- paper 1 doc ---")
doc = p.find_one({"paper": 1})
doc.pop("_id", None)
for k, v in doc.items():
    print(" ", k, "=", v)

print("\n--- paper 6 Q131 (answer mismatch sample) ---")
d = q.find_one({"paper": 6, "number": 131}, {"_id": 0, "answer_letter": 1, "answer_letter_gu": 1,
                                               "answer_mismatch": 1, "languages": 1})
print(" ", d)

c.close()
