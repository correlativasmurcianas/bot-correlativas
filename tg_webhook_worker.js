export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const expectedSecret = (env.TG_WEBHOOK_SECRET || "").trim();
    const botToken = (env.TELEGRAM_BOT_TOKEN || "").trim();
    const expectedChatId = String(env.TELEGRAM_CHAT_ID || "").trim();
    const ghPat = (env.GH_PAT || "").trim();

    if (url.pathname === "/status") {
      return Response.json({
        status: "online",
        has_secret: Boolean(expectedSecret),
        has_bot_token: Boolean(botToken),
        has_chat_id: Boolean(expectedChatId),
        has_gh_pat: Boolean(ghPat),
        has_kv: Boolean(env.TG_UPDATES),
      });
    }

    if (url.pathname === "/webhook" && request.method === "POST") {
      const secHdr = (request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "").trim();
      if (!expectedSecret || secHdr !== expectedSecret) {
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
      const incomingChatId = String(cb?.message?.chat?.id ?? msg?.chat?.id ?? "").trim();

      if (expectedChatId && incomingChatId !== expectedChatId) {
        if (cb?.id && botToken) {
          ctx.waitUntil(tgCall(botToken, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: "No autorizado.",
          }));
        }
        return Response.json({ ok: true });
      }

      if (env.TG_UPDATES && upd?.update_id) {
        const key = `upd_${String(upd.update_id).padStart(12, "0")}`;
        try {
          await env.TG_UPDATES.put(key, JSON.stringify(upd), { expirationTtl: 604800 });
        } catch (e) {
          console.error("Error guardando en KV:", e);
        }
      }

      if (cb?.id && cb?.data && botToken) {
        const [accion, aidRaw] = String(cb.data).split(":", 2);
        const aid = String(aidRaw || "").replace(/[<>&]/g, "");
        const msgId = cb.message?.message_id;
        const isMedia = Boolean(cb.message?.video || cb.message?.photo || cb.message?.document);
        const targetChat = incomingChatId || expectedChatId;

        const label = accion === "APROBAR"
          ? "✅ Aceptada. Procesando..."
          : accion === "RECHAZAR"
            ? "❌ Rechazada."
            : "✏️ Escribe tu modificación...";

        ctx.waitUntil(tgCall(botToken, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: label,
        }));

        if (msgId && targetChat && (accion === "APROBAR" || accion === "RECHAZAR")) {
          const htmlTxt = `${accion === "APROBAR" ? "✅ <b>ACEPTADA</b>" : "❌ <b>RECHAZADA</b>"} · <code>${aid}</code>\n<i>Procesando en GitHub Actions...</i>`;
          ctx.waitUntil(
            isMedia
              ? tgCall(botToken, "editMessageCaption", {
                  chat_id: targetChat,
                  message_id: msgId,
                  parse_mode: "HTML",
                  caption: htmlTxt,
                })
              : tgCall(botToken, "editMessageText", {
                  chat_id: targetChat,
                  message_id: msgId,
                  parse_mode: "HTML",
                  text: htmlTxt,
                })
          );
        } else if (accion === "MODIFICAR" && targetChat) {
          ctx.waitUntil(tgCall(botToken, "sendMessage", {
            chat_id: targetChat,
            parse_mode: "HTML",
            text: `✏️ <b>Modificar</b> <code>${aid}</code>\nResponde a este mensaje con:\n<code>HORA: 2026-12-28 20:15</code>\n<code>TITULO: ...</code>\n<code>HOOK: ...</code>\n<code>GUION: ...</code>\n<code>ESTILO: FB_CRONICA_RECORTE | FB_ARCHIVO_VIVO | FB_MISTERIO_DEBATE</code>\n<code>COPY: ...</code>\n<code>NOTAS: ...</code>`,
            reply_markup: { force_reply: true, selective: true },
          }));
        }
      }

      if (ghPat) {
        ctx.waitUntil(fetch(
          "https://api.github.com/repos/correlativasmurcianas/bot-correlativas/actions/workflows/ecosistema_diario.yml/dispatches",
          {
            method: "POST",
            headers: {
              "Authorization": `Bearer ${ghPat}`,
              "Accept": "application/vnd.github+json",
              "User-Agent": "Correlativas-TG-Worker",
              "Content-Type": "application/json",
            },
            body: JSON.stringify({
              ref: "main",
              inputs: { modo: "solo_telegram_y_publicar", dry_run: "false" },
            }),
          }
        ).catch((err) => console.error("Error disparando GitHub dispatch:", err)));
      }

      return Response.json({ ok: true });
    }

    const authHdr = (request.headers.get("Authorization") || "").trim();
    if (!expectedSecret || authHdr !== `Bearer ${expectedSecret}`) {
      return new Response("Unauthorized", { status: 401 });
    }

    if (url.pathname === "/updates" && request.method === "GET") {
      if (!env.TG_UPDATES) {
        return Response.json({ ok: true, updates: [] });
      }
      const list = await env.TG_UPDATES.list({ prefix: "upd_", limit: 50 });
      const updates = [];
      for (const k of list.keys) {
        const raw = await env.TG_UPDATES.get(k.name);
        if (raw) {
          try {
            updates.push({ key: k.name, update: JSON.parse(raw) });
          } catch {
            // Ignorar entradas dañadas
          }
        }
      }
      return Response.json({ ok: true, updates });
    }

    if (url.pathname === "/ack" && request.method === "POST") {
      if (!env.TG_UPDATES) {
        return Response.json({ ok: true });
      }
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