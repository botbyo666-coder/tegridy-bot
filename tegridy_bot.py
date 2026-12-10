import os
import logging
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from telegram.ext import Application, CommandHandler, ContextTypes
from supabase import create_client
from datetime import datetime

BOT_TOKEN   = os.environ["BOT_TOKEN"]  # à mettre dans Render > Environment (ne plus l'écrire dans le code)
MINIAPP_URL = "https://tegridy.netlify.app/"
SB_URL      = "https://qcmanyxzgnxypensibqt.supabase.co"
SB_KEY      = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InFjbWFueXh6Z254eXBlbnNpYnF0Iiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODc1NTgzNjcsImV4cCI6MjEwMzEzNDM2N30.YnVyBmWw60frN2YdGreElMs3hQAW-E_ThfaqVCxcFM4"
LOGO_URL    = "https://stashmemedia.b-cdn.net/1788183519196_qfq7kfz0elb.png"
ADMIN_IDS   = [8480676670,7818211775]

WELCOME_TEXT = """👨🏽‍🌾 *Bienvenue chez TEGRIDY !*

Découvrez une larges sélection de produits d'exception, sélectionnés pour vous satisfaire.⭐

"""

supabase = create_client(SB_URL, SB_KEY)

def log_visit(user):
    try:
        supabase.table("bot_visits").insert({
            "telegram_id": user.id,
            "username": user.username or "",
            "first_name": user.first_name or "",
            "visited_at": datetime.utcnow().isoformat()
        }).execute()
    except Exception as e:
        logging.error(f"log_visit: {e}")

def escape_md(text):
    # Échappe les caractères spéciaux Markdown (_,*,`,[) dans un texte fourni par
    # l'utilisateur Telegram (nom, pseudo) pour éviter que /stats plante en silence
    # si quelqu'un a un de ces caractères dans son nom.
    if not text:
        return text
    for ch in ['_', '*', '`', '[']:
        text = text.replace(ch, '\\' + ch)
    return text

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")
    def log_message(self, *args):
        pass

def run_health():
    HTTPServer(('0.0.0.0', 8080), HealthHandler).serve_forever()

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    log_visit(user)

    # Bouton avec expand=True pour ouvrir en plein écran
    kb = [[InlineKeyboardButton(
        "Ouvrir la boutique",
        web_app=WebAppInfo(url=MINIAPP_URL)
    )]]

    try:
        msg = await update.message.reply_photo(
            photo=LOGO_URL,
            caption=WELCOME_TEXT,
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(kb)
        )
    except Exception:
        await update.message.reply_text(
            WELCOME_TEXT,
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(kb)
        )

async def broadcast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if ADMIN_IDS and update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ Accès refusé.")
        return

    # On récupère le texte BRUT après "/broadcast " pour garder les sauts de ligne
    # et espacements tels que tapés (context.args casse la mise en page).
    full_text = update.message.text or ""
    parts = full_text.split(' ', 1)
    if len(parts) < 2 or not parts[1].strip():
        await update.message.reply_text("Usage : /broadcast Votre message")
        return
    msg = parts[1]

    try:
        visits = supabase.table("bot_visits").select("telegram_id").execute()
    except Exception as e:
        await update.message.reply_text(f"⚠️ Impossible de contacter la base de données (elle se réveille peut-être). Réessaie dans 10-15 secondes.\n\nDétail : {e}")
        return
    ids = list(set([v["telegram_id"] for v in visits.data]))

    # On crée une entrée "broadcast" pour pouvoir le supprimer plus tard
    bc = supabase.table("broadcasts").insert({
        "text": msg,
        "sent_at": datetime.utcnow().isoformat()
    }).execute()
    broadcast_id = bc.data[0]["id"]

    sent = 0
    sent_rows = []
    for tid in ids:
        try:
            m = await context.bot.send_message(chat_id=tid, text=msg, parse_mode="Markdown")
            sent += 1
            sent_rows.append({"broadcast_id": broadcast_id, "chat_id": tid, "message_id": m.message_id})
        except Exception:
            pass

    if sent_rows:
        supabase.table("broadcast_messages").insert(sent_rows).execute()

    short_id = str(broadcast_id)[:8]
    await update.message.reply_text(
        f"✅ Envoyé à {sent} utilisateurs.\n🆔 ID : `{short_id}`\nPour le supprimer : /delbroadcast {short_id}",
        parse_mode="Markdown"
    )

async def broadcasts_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if ADMIN_IDS and update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ Accès refusé.")
        return
    rows = supabase.table("broadcasts").select("id, text, sent_at").order("sent_at", desc=True).limit(10).execute()
    if not rows.data:
        await update.message.reply_text("Aucune diffusion enregistrée.")
        return
    lines = []
    for r in rows.data:
        preview = (r["text"] or "")[:60].replace("\n", " ")
        if len(r["text"] or "") > 60:
            preview += "..."
        short_id = str(r["id"])[:8]
        lines.append(f"🆔 `{short_id}` — {preview}")
    await update.message.reply_text(
        "📋 *Dernières diffusions :*\n\n" + "\n".join(lines) + "\n\nSupprimer : /delbroadcast <id>",
        parse_mode="Markdown"
    )

async def delbroadcast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if ADMIN_IDS and update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ Accès refusé.")
        return
    if not context.args:
        await update.message.reply_text("Usage : /delbroadcast <id>\n(l'id est donné après chaque /broadcast, ou via /broadcasts)")
        return
    short_id = context.args[0]

    # On retrouve le broadcast complet à partir de l'id court (préfixe)
    rows = supabase.table("broadcasts").select("id").execute()
    match = next((r for r in rows.data if str(r["id"]).startswith(short_id)), None)
    if not match:
        await update.message.reply_text("❌ Aucune diffusion trouvée avec cet id.")
        return
    broadcast_id = match["id"]

    msgs = supabase.table("broadcast_messages").select("chat_id, message_id").eq("broadcast_id", broadcast_id).execute()
    deleted, failed = 0, 0
    for m in msgs.data:
        try:
            await context.bot.delete_message(chat_id=m["chat_id"], message_id=m["message_id"])
            deleted += 1
        except Exception:
            failed += 1

    supabase.table("broadcast_messages").delete().eq("broadcast_id", broadcast_id).execute()
    supabase.table("broadcasts").delete().eq("id", broadcast_id).execute()

    await update.message.reply_text(
        f"🗑️ Supprimé chez {deleted} utilisateurs.\n"
        f"⚠️ {failed} échecs (message trop vieux de +48h, ou utilisateur qui a bloqué le bot)."
    )

async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if ADMIN_IDS and update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ Accès refusé.")
        return
    
    try:
        visits = supabase.table("bot_visits").select("telegram_id, username, first_name, visited_at").execute()
    except Exception as e:
        await update.message.reply_text(f"⚠️ Impossible de contacter la base de données (elle se réveille peut-être). Réessaie dans 10-15 secondes.\n\nDétail : {e}")
        return
    ids = list(set([v["telegram_id"] for v in visits.data]))
    
    # Liste des users (texte brut : pas de Markdown, donc aucun pseudo ne peut casser le message)
    lines = []
    seen = set()
    for v in visits.data:
        if v["telegram_id"] not in seen:
            seen.add(v["telegram_id"])
            username = f"@{v['username']}" if v['username'] else "pas de @"
            name = v['first_name'] or "?"
            lines.append(f"👤 {name} | {username} | {v['telegram_id']}")

    header = f"📊 Stats TEGRIDY (v2)\n\n👥 Uniques : {len(ids)}\n📬 Total visites : {len(visits.data)}\n\nListe des utilisateurs :"
    # Telegram limite à 4096 caractères : on coupe par lignes entières (jamais au milieu d'une ligne)
    chunks, cur = [], header
    for ln in lines:
        if len(cur) + len(ln) + 1 > 3500:
            chunks.append(cur)
            cur = ""
        cur += ("\n" if cur else "") + ln
    chunks.append(cur)
    for chunk in chunks:
        await update.message.reply_text(chunk)

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    logging.error(f"Erreur non gérée: {context.error}")
    try:
        if isinstance(update, Update) and update.effective_message:
            await update.effective_message.reply_text(
                f"⚠️ Une erreur est survenue, réessaie.\n\nDétail technique : {context.error}"
            )
    except Exception:
        pass

def main():
    logging.basicConfig(level=logging.INFO)
    threading.Thread(target=run_health, daemon=True).start()
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("broadcast", broadcast_cmd))
    app.add_handler(CommandHandler("broadcasts", broadcasts_cmd))
    app.add_handler(CommandHandler("delbroadcast", delbroadcast_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_error_handler(error_handler)
    print("✅ Bot TEGRIDY lancé")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
