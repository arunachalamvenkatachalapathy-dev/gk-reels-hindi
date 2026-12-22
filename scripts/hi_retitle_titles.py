"""
One-off maintenance: retitle already-published Hindi videos whose public title
was cut down to a fragment of the question.

Reads the published state branch, asks YouTube for the current title and
description of each published video, recovers the question the card was built
from out of the description ("❓ ..."), and rewrites the title with the current
title logic when the old one was a truncated fragment. Idempotent: a second run
skips anything already correct.
"""
import json
import os
import re
import sys
import time

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import seo_agent  # noqa: E402

LIMIT = int(os.environ.get("RETITLE_LIMIT", "100"))
PAUSE = float(os.environ.get("RETITLE_PAUSE", "1.2"))
REPORT = os.environ.get("RETITLE_REPORT", "retitle_report.json")

# The fragment templates the old title builder pasted a cut-down entity into.
SUFFIX_PATTERNS = [
    r" का सच! 😱 .*#shorts$",
    r" महत्वपूर्ण सवाल! 🎯 .*#shorts$",
    r" आज का GK सवाल 🔥 .*#shorts$",
    r" का सही उत्तर क्या है\? ⚡ .*#shorts$",
    r" स्पेशल क्विज! 🧠 .*#shorts$",
    r" क्या आप जानते हैं\? 🤔 .*#shorts$",
    r" बार-बार पूछा गया! 🎯 .*#shorts$",
    r" का सच! .*#shorts$",
    r" \| .*#shorts$",
]


def youtube_client():
    creds = Credentials(
        token=None,
        refresh_token=os.environ["YT_REFRESH_TOKEN"].strip().strip('"\''),
        client_id=os.environ["YT_CLIENT_ID"].strip().strip('"\''),
        client_secret=os.environ["YT_CLIENT_SECRET"].strip().strip('"\''),
        token_uri="https://oauth2.googleapis.com/token",
    )
    return build("youtube", "v3", credentials=creds)


def question_from_description(description):
    for line in (description or "").splitlines():
        line = line.strip()
        if line.startswith("❓"):
            return line.lstrip("❓").strip()
    return None


def classify(title, question):
    """Return 'broken', 'ok' or 'other' for a public title against its question."""
    raw = question.strip()
    clean = seo_agent.clean_hindi_text(raw).strip()
    for pattern in SUFFIX_PATTERNS:
        match = re.search(pattern, title)
        if not match:
            continue
        prefix = title[: match.start()].strip()
        if not prefix:
            return "other"
        for candidate in (raw, clean):
            stem = re.sub(r"[\s?।!]+$", "", candidate)
            if stem.startswith(prefix) and len(prefix) < len(stem):
                return "broken"
        return "ok"
    return "other"


def new_title_for(question):
    clean = seo_agent.clean_hindi_text(question).strip()
    topic, _tags, _hashtags = seo_agent.detect_topic_hi(clean)
    title, _entity = seo_agent.format_smart_title_hi({"question": question}, 1, 1, topic)
    return title


def main():
    state_path = sys.argv[1]
    with open(state_path, encoding="utf-8") as handle:
        state = json.load(handle)

    videos = {}
    for key, slot in (state.get("slots") or {}).items():
        video_id = slot.get("youtube_id")
        if video_id and slot.get("status") == "published":
            videos[video_id] = {
                "slot": key,
                "question_id": slot.get("question_id"),
                "published_at": slot.get("published_at"),
            }

    youtube = youtube_client()
    ids = list(videos)
    snippets = {}
    for start in range(0, len(ids), 50):
        batch = ids[start:start + 50]
        try:
            response = youtube.videos().list(part="snippet", id=",".join(batch), maxResults=50).execute()
        except HttpError as exc:
            print("list failed:", exc)
            break
        for item in response.get("items", []):
            snippets[item["id"]] = item["snippet"]

    report = {
        "published_videos": len(ids),
        "readable": len(snippets),
        "broken_titles": 0,
        "retitled": 0,
        "failed": 0,
        "skipped_limit": 0,
        "no_question": [],
        "other_form": [],
        "changes": [],
        "pending": [],
        "errors": [],
        "quota_stop": False,
    }

    work = []
    for video_id, snippet in snippets.items():
        question = question_from_description(snippet.get("description"))
        meta = videos[video_id]
        if not question:
            report["no_question"].append({"video_id": video_id, "question_id": meta.get("question_id"),
                                          "title": snippet.get("title")})
            continue
        verdict = classify(snippet.get("title", ""), question)
        if verdict == "broken":
            report["broken_titles"] += 1
            work.append((video_id, snippet, question, meta))
        elif verdict == "other":
            report["other_form"].append({"video_id": video_id, "question_id": meta.get("question_id"),
                                         "title": snippet.get("title"), "question": question})

    for video_id, snippet, question, meta in work:
        if report["retitled"] + report["failed"] >= LIMIT:
            report["skipped_limit"] += 1
            continue
        title = new_title_for(question)
        if not title or len(title) > 100 or "<" in title or ">" in title:
            report["errors"].append({"video_id": video_id, "error": "invalid new title", "title": title})
            report["failed"] += 1
            continue
        body_snippet = {
            "title": title,
            "description": snippet.get("description", ""),
            "categoryId": snippet.get("categoryId") or "27",
        }
        if snippet.get("tags"):
            body_snippet["tags"] = snippet["tags"]
        if snippet.get("defaultLanguage"):
            body_snippet["defaultLanguage"] = snippet["defaultLanguage"]
        if snippet.get("defaultAudioLanguage"):
            body_snippet["defaultAudioLanguage"] = snippet["defaultAudioLanguage"]
        report["pending"].append({
            "video_id": video_id,
            "question_id": meta.get("question_id"),
            "slot": meta.get("slot"),
            "old_title": snippet.get("title"),
            "new_title": title,
            "question": question,
        })
        try:
            youtube.videos().update(part="snippet", body={"id": video_id, "snippet": body_snippet}).execute()
        except HttpError as exc:
            text = str(exc)
            report["failed"] += 1
            report["errors"].append({"video_id": video_id, "error": text[:300]})
            if "quotaExceeded" in text or "quota" in text.lower():
                report["quota_stop"] = True
                break
            continue
        report["retitled"] += 1
        report["changes"].append({
            "video_id": video_id,
            "question_id": meta.get("question_id"),
            "slot": meta.get("slot"),
            "old_title": snippet.get("title"),
            "new_title": title,
            "question": question,
        })
        print("retitled", video_id, "->", title)
        time.sleep(PAUSE)

    with open(REPORT, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in report.items() if not isinstance(v, list)}, ensure_ascii=False))
    print("no_question:", len(report["no_question"]), "other_form:", len(report["other_form"]),
          "errors:", len(report["errors"]))


if __name__ == "__main__":
    main()
