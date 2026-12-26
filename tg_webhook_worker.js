export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    if (url.pathname === "/webhook" && request.method === "POST") {
      const secHdr = request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "";
      if (!env.TG_WEBHOOK_SECRET || secHdr !== env.TG_WEBHOOK_SECRET) {
        return new Response("Forbidden", { status: 403 });
      }

      let upd;
      try {
        upd = await request.json();
      } catch {
        return new Response("Bad Request", { status: 400 });
      }

      const cb = upd?.callback_query;
      const msg = upd?.message;
      const chatId = cb?.message?.chat?.id ?? msg?.chat?.id;
      if (String(chatId || "") !== String(env.TELEGRAM_CHAT_ID || "")) {
        if (cb?.id) {
          ctx.waitUntil(tgCall(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: "No autorizado.",
          }));
        }
        return Response.json({ ok: true });
      }

      const key = `upd_${String(upd.update_id).padStart(12, "0")}`;
      await env.TG_UPDATES.put(key, JSON.stringify(upd), { expirationTtl: 604800 });

      if (cb?.id && cb?.data) {
        const [accion, aid] = String(cb.data).split(":", 2);
        const msgId = cb.message?.message_id;
        const label = accion === "APROBAR"
          ? "✅ Aceptada. Sincronizando..."
          : accion === "RECHAZAR"
            ? "❌ Rechazada."
            : "✏️ Escribe tu modificación...";
        ctx.waitUntil(tgCall(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: label,
        }));
        if (msgId && (accion === "APROBAR" || accion === "RECHAZAR")) {
          ctx.waitUntil(tgCall(env.TELEGRAM_BOT_TOKEN, "editMessageText", {
            chat_id: env.TELEGRAM_CHAT_ID,
            message_id: msgId,
            parse_mode: "HTML",
            text: `${accion === "APROBAR" ? "✅ <b>APROBADA</b>" : "❌ <b>RECHAZADA</b>"} · <code>${aid}</code>\n<i>Sincronizando con el sistema...</i>`,
          }));
        } else if (accion === "MODIFICAR") {
          ctx.waitUntil(tgCall(env.TELEGRAM_BOT_TOKEN, "sendMessage", {
            chat_id: env.TELEGRAM_CHAT_ID,
            parse_mode: "HTML",
            text: `✏️ <b>Modificar</b> <code>${aid}</code>\nResponde a este mensaje con:\n<code>HORA: 2026-12-28 20:15</code>\n<code>TITULO: ...</code>\n<code>HOOK: ...</code>\n<code>COPY: ...</code>\n<code>NOTAS: ...</code>`,
            reply_markup: { force_reply: true, selective: true },
          }));
        }
      }

      if (env.GH_PAT) {
        ctx.waitUntil(fetch(
          "https://api.github.com/repos/correlativasmurcianas/bot-correlativas/actions/workflows/ecosistema_diario.yml/dispatches",
          {
            method: "POST",
            headers: {
              "Authorization": `Bearer ${env.GH_PAT}`,
              "Accept": "application/vnd.github+json",
              "User-Agent": "Correlativas-TG-Worker",
              "Content-Type": "application/json",
            },
            body: JSON.stringify({
              ref: "main",
              inputs: { modo: "solo_telegram_y_publicar", dry_run: "false" },
            }),
          }
        ));
      }
      return Response.json({ ok: true });
    }

    const auth = request.headers.get("Authorization") || "";
    if (!env.TG_WEBHOOK_SECRET || auth !== `Bearer ${env.TG_WEBHOOK_SECRET}`) {
      return new Response("Unauthorized", { status: 401 });
    }

    if (url.pathname === "/updates" && request.method === "GET") {
      const list = await env.TG_UPDATES.list({ prefix: "upd_", limit: 50 });
      const updates = [];
      for (const k of list.keys) {
        const raw = await env.TG_UPDATES.get(k.name);
        if (raw) updates.push({ key: k.name, update: JSON.parse(raw) });
      }
      return Response.json({ ok: true, updates });
    }

    if (url.pathname === "/ack" && request.method === "POST") {
      let body;
      try {
        body = await request.json();
      } catch {
        return new Response("Bad Request", { status: 400 });
      }
      for (const k of (body?.keys || [])) {
        await env.TG_UPDATES.delete(String(k));
      }
      return Response.json({ ok: true });
    }

    return new Response("Not Found", { status: 404 });
  },
};

function tgCall(token, method, payload) {
  return fetch(`https://api.telegram.org/bot${token}/${method}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}