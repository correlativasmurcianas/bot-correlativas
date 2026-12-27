export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const expectedSecret = (env.TG_WEBHOOK_SECRET || "").trim();
    const botToken = (env.TELEGRAM_BOT_TOKEN || "").trim();
    const expectedChatId = String(env.TELEGRAM_CHAT_ID || "").trim();
    const ghPat = (env.GH_PAT || "").trim();

    if (url.pathname === "/status") {
      let lastDebug = null;
      if (env.TG_UPDATES) {
        try {
          const raw = await env.TG_UPDATES.get("last_debug");
          if (raw) lastDebug = JSON.parse(raw);
        } catch {
          lastDebug = null;
        }
      }
      return Response.json({
        status: "online",
        has_secret: Boolean(expectedSecret),
        has_bot_token: Boolean(botToken),
        has_chat_id: Boolean(expectedChatId),
        has_gh_pat: Boolean(ghPat),
        has_kv: Boolean(env.TG_UPDATES),
        last_debug: lastDebug,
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
      const chatMatch = !expectedChatId || incomingChatId === expectedChatId;

      if (!chatMatch) {
        ctx.waitUntil((async () => {
          if (cb?.id && botToken) {
            await tgCall(botToken, "answerCallbackQuery", {
              callback_query_id: cb.id,
              text: "No autorizado.",
            }).catch(() => {});
          }
          if (env.TG_UPDATES) {
            await env.TG_UPDATES.put("last_debug", JSON.stringify({
              time: new Date().toISOString(),
              chat_match: false,
              incoming_chat_len: incomingChatId.length,
              expected_chat_len: expectedChatId.length,
              incoming_chat_end: incomingChatId.slice(-3),
              expected_chat_end: expectedChatId.slice(-3),
            })).catch(() => {});
          }
        })());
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

      ctx.waitUntil((async () => {
        const dbg = {
          time: new Date().toISOString(),
          chat_match: true,
          accion: cb?.data ? String(cb.data).split(":", 1)[0] : (msg ? "message" : "other"),
          edit_status: null,
          edit_desc: null,
          gh_status: null,
        };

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

          await tgCall(botToken, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: label,
          }).catch(() => {});

          if (msgId && targetChat && (accion === "APROBAR" || accion === "RECHAZAR")) {
            const htmlTxt = `${accion === "APROBAR" ? "✅ <b>ACEPTADA</b>" : "❌ <b>RECHAZADA</b>"} · <code>${aid}</code>\n<i>Procesando en GitHub Actions...</i>`;
            try {
              const rEdit = await (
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
              dbg.edit_status = rEdit.status;
              if (!rEdit.ok) {
                dbg.edit_desc = (await rEdit.text()).slice(0, 180);
              }
            } catch (e) {
              dbg.edit_desc = String(e).slice(0, 120);
            }
          } else if (accion === "MODIFICAR" && targetChat) {
            try {
              const rMod = await tgCall(botToken, "sendMessage", {
                chat_id: targetChat,
                parse_mode: "HTML",
                text: `✏️ <b>Modificar</b> <code>${aid}</code>\nResponde a este mensaje con:\n<code>HORA: 2026-12-28 20:15</code>\n<code>TITULO: ...</code>\n<code>HOOK: ...</code>\n<code>GUION: ...</code>\n<code>ESTILO: FB_CRONICA_RECORTE | FB_ARCHIVO_VIVO | FB_MISTERIO_DEBATE</code>\n<code>COPY: ...</code>\n<code>NOTAS: ...</code>`,
                reply_markup: { force_reply: true, selective: true },
              });
              dbg.edit_status = rMod.status;
              if (!rMod.ok) dbg.edit_desc = (await rMod.text()).slice(0, 180);
            } catch (e) {
              dbg.edit_desc = String(e).slice(0, 120);
            }
          }
        }

        if (ghPat) {
          try {
            const rGh = await fetch(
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
            );
            dbg.gh_status = rGh.status;
          } catch (e) {
            dbg.gh_status = String(e).slice(0, 80);
          }
        }

        if (env.TG_UPDATES) {
          await env.TG_UPDATES.put("last_debug", JSON.stringify(dbg)).catch(() => {});
        }
      })());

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