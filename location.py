
import os
import re
import json
import time
import base64
import zipfile
import tempfile
import asyncio
import threading
import urllib.request
import urllib.error

from pathlib import PurePosixPath
from flask import Flask, jsonify

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

# ========== SETTINGS ==========

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()

GITHUB_OWNER = "hsain682"
GITHUB_REPO = "hussein9"
GITHUB_BRANCH = "main"

DEVELOPER = "@o_i1v"

MAX_ZIP_SIZE = 15 * 1024 * 1024
MAX_TOTAL_SIZE = 25 * 1024 * 1024
MAX_FILES = 80

# ========== WEB SERVICE ==========

web = Flask(__name__)


@web.route("/")
def home():
    return jsonify({
        "status": "online",
        "service": "HUSSEIN9 HOST",
        "bot": "running"
    })


@web.route("/health")
def health():
    return "OK", 200


def run_web():
    port = int(os.environ.get("PORT", 10000))
    web.run(
        host="0.0.0.0",
        port=port,
        debug=False,
        use_reloader=False
    )


# ========== GITHUB API ==========

def github_api(endpoint, method="GET", data=None):

    if not GITHUB_TOKEN:
        raise Exception(
            "GITHUB_TOKEN غير موجود في Render Environment."
        )

    url = "https://api.github.com" + endpoint

    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "HUSSEIN9-HOST-BOT",
    }

    body = None

    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = urllib.request.Request(
        url,
        data=body,
        headers=headers,
        method=method,
    )

    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read()
            return json.loads(raw) if raw else {}

    except urllib.error.HTTPError as error:
        detail = error.read().decode(
            "utf-8",
            errors="replace"
        )

        raise Exception(
            f"GitHub HTTP {error.code}: {detail[:500]}"
        )

    except urllib.error.URLError as error:
        raise Exception(
            f"تعذر الاتصال بـ GitHub: {error.reason}"
        )


# ========== ZIP SECURITY ==========

def safe_zip_files(zip_path):

    files = {}
    total_size = 0

    forbidden = {
        ".exe", ".apk", ".bat", ".sh",
        ".dll", ".so", ".py", ".php"
    }

    with zipfile.ZipFile(zip_path, "r") as archive:

        entries = archive.infolist()

        if len(entries) > MAX_FILES:
            raise Exception(
                "الملف يحتوي على ملفات كثيرة جداً."
            )

        for item in entries:

            if item.is_dir():
                continue

            name = item.filename.replace("\\", "/")
            path = PurePosixPath(name)

            if path.is_absolute() or ".." in path.parts:
                raise Exception(
                    "مسار غير آمن داخل ZIP."
                )

            if not path.parts:
                continue

            if path.suffix.lower() in forbidden:
                raise Exception(
                    f"نوع الملف غير مسموح: {path.suffix}"
                )

            if item.file_size > MAX_TOTAL_SIZE:
                raise Exception(
                    "حجم ملف داخلي كبير جداً."
                )

            total_size += item.file_size

            if total_size > MAX_TOTAL_SIZE:
                raise Exception(
                    "حجم الملفات بعد فك الضغط كبير جداً."
                )

            content = archive.read(item)
            clean_name = str(path)

            if clean_name in files:
                raise Exception(
                    "يوجد ملف مكرر بالاسم نفسه."
                )

            files[clean_name] = content

    names = list(files.keys())

    first_parts = {
        name.split("/")[0]
        for name in names
    }

    if len(first_parts) == 1:

        root = next(iter(first_parts))

        if all("/" in name for name in names):

            prefix = root + "/"

            files = {
                name[len(prefix):]: content
                for name, content in files.items()
                if name.startswith(prefix)
            }

    if "index.html" not in {
        name.lower(): name
        for name in files
    }:
        raise Exception(
            "لم أجد index.html في المجلد الرئيسي للموقع."
        )

    return files


# ========== PUBLISH WEBSITE ==========

def publish_to_github(files, user_id):

    project = "site-" + str(int(time.time()))
    folder = f"sites/{user_id}/{project}"

    base = (
        f"/repos/{GITHUB_OWNER}/"
        f"{GITHUB_REPO}"
    )

    ref = github_api(
        base + f"/git/ref/heads/{GITHUB_BRANCH}"
    )

    parent_sha = ref["object"]["sha"]

    parent = github_api(
        base + f"/git/commits/{parent_sha}"
    )

    base_tree = parent["tree"]["sha"]

    tree_entries = []

    for filename, content in files.items():

        blob = github_api(
            base + "/git/blobs",
            "POST",
            {
                "content": base64.b64encode(
                    content
                ).decode("utf-8"),
                "encoding": "base64",
            },
        )

        tree_entries.append({
            "path": f"{folder}/{filename}",
            "mode": "100644",
            "type": "blob",
            "sha": blob["sha"],
        })

    new_tree = github_api(
        base + "/git/trees",
        "POST",
        {
            "base_tree": base_tree,
            "tree": tree_entries,
        },
    )

    commit = github_api(
        base + "/git/commits",
        "POST",
        {
            "message": (
                f"Publish website for user {user_id}"
            ),
            "tree": new_tree["sha"],
            "parents": [parent_sha],
        },
    )

    github_api(
        base + f"/git/refs/heads/{GITHUB_BRANCH}",
        "PATCH",
        {"sha": commit["sha"]},
    )

    return (
        f"https://{GITHUB_OWNER}.github.io/"
        f"{GITHUB_REPO}/{folder}/"
    )


# ========== TELEGRAM COMMANDS ==========

async def start(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    message = (
        "🚀 أهلاً بك في HUSSEIN9 HOST\n\n"
        "📦 أرسل ملف ZIP يحتوي على موقعك.\n"
        "يجب أن يحتوي على index.html في المجلد الرئيسي.\n\n"
        "🌐 سأقوم بنشر موقعك وإرسال الرابط إليك تلقائياً.\n\n"
        f"👨‍💻 المطور: {DEVELOPER}"
    )

    await update.message.reply_text(message)


async def help_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    await update.message.reply_text(
        "📦 طريقة الاستخدام:\n\n"
        "1- جهّز موقعك بصيغة ZIP.\n"
        "2- ضع index.html في المجلد الرئيسي.\n"
        "3- أرسل الملف هنا.\n"
        "4- انتظر رابط موقعك.\n\n"
        f"👨‍💻 المطور: {DEVELOPER}"
    )


async def myid(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    await update.message.reply_text(
        f"🆔 رقم حسابك: {update.effective_user.id}"
    )


# ========== ZIP UPLOAD ==========

async def receive_zip(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    document = update.message.document

    if (
        not document.file_name
        or not document.file_name.lower().endswith(".zip")
    ):
        await update.message.reply_text(
            "❌ أرسل ملف ZIP فقط."
        )
        return

    if (
        document.file_size
        and document.file_size > MAX_ZIP_SIZE
    ):
        await update.message.reply_text(
            "❌ حجم ZIP أكبر من 15MB."
        )
        return

    status = await update.message.reply_text(
        "⏳ استلمت ملفك، أفحص الموقع الآن..."
    )

    try:

        with tempfile.TemporaryDirectory() as temp:

            zip_path = os.path.join(
                temp,
                "project.zip"
            )

            tg_file = await document.get_file()

            await tg_file.download_to_drive(
                zip_path
            )

            files = await asyncio.to_thread(
                safe_zip_files,
                zip_path,
            )

            await status.edit_text(
                "✅ الفحص ناجح.\n"
                "⏳ جارٍ رفع الموقع إلى GitHub..."
            )

            link = await asyncio.to_thread(
                publish_to_github,
                files,
                update.effective_user.id,
            )

        await status.edit_text(
            "🎉 تم رفع موقعك بنجاح!\n\n"
            f"🌐 رابط الموقع:\n{link}\n\n"
            "قد يحتاج الرابط دقيقة أو أكثر حتى يصبح جاهزاً.\n\n"
            f"👨‍💻 المطور: {DEVELOPER}"
        )

    except Exception as error:

        print(
            "UPLOAD ERROR:",
            repr(error)
        )

        await status.edit_text(
            "❌ لم يكتمل النشر.\n\n"
            f"السبب: {str(error)[:1200]}"
        )


# ========== ERROR HANDLER ==========

async def error_handler(
    update: object,
    context: ContextTypes.DEFAULT_TYPE
):

    print(
        "BOT ERROR:",
        repr(context.error)
    )


# ========== MAIN ==========

def main():

    if not BOT_TOKEN:
        print("ERROR: BOT_TOKEN is missing.")
        return

    if not GITHUB_TOKEN:
        print("ERROR: GITHUB_TOKEN is missing.")
        return

    threading.Thread(
        target=run_web,
        daemon=True
    ).start()

    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .build()
    )

    app.add_handler(
        CommandHandler("start", start)
    )

    app.add_handler(
        CommandHandler("help", help_command)
    )

    app.add_handler(
        CommandHandler("myid", myid)
    )

    app.add_handler(
        MessageHandler(
            filters.Document.ALL,
            receive_zip
        )
    )

    app.add_error_handler(error_handler)

    print("HUSSEIN9 HOST is running...")

    app.run_polling()


if __name__ == "__main__":
    main()
