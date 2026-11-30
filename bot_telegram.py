import requests
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

TOKEN = "9005443097:AAFlm-Mc-2eyihLEHHR8gXsEpJh3WDdW-Ks"
MIO_ID = 792899484

def formatta_numero(n):
    if n is None:
        return "Non disponibile"
    try:
        n = float(n)
        if n >= 1_000_000:
            return f"${n/1_000_000:.2f}M"
        elif n >= 1_000:
            return f"${n/1_000:.1f}K"
        else:
            return f"${n:.0f}"
    except:
        return "Non disponibile"

def analizza_token(mint):
    url_rug = f"https://api.rugcheck.xyz/v1/tokens/{mint}/report"
    risposta_rug = requests.get(url_rug)

    if risposta_rug.status_code != 200:
        return "Errore: non riesco ad analizzare questo token. Controlla l'indirizzo."

    dati = risposta_rug.json()

    nome = dati.get("tokenMeta", {}).get("name", "Non disponibile")
    simbolo = dati.get("tokenMeta", {}).get("symbol", "Non disponibile")
    score = dati.get("score", 0) or 0

    mint_authority = dati.get("token", {}).get("mintAuthority")
    freeze_authority = dati.get("token", {}).get("freezeAuthority")

    top_holders = dati.get("topHolders", []) or []
    percentuale_top = 0
    insider_in_top = 0
    for holder in top_holders[:10]:
        percentuale_top += holder.get("pct", 0) or 0
        if holder.get("insider") or holder.get("isInsider"):
            insider_in_top += 1

    lp_locked_pct = None
    markets = dati.get("markets", []) or []
    for market in markets:
        if "lp" in market and market["lp"].get("lpLockedPct") is not None:
            lp_locked_pct = market["lp"].get("lpLockedPct")
            break

    creator_tokens = dati.get("creatorTokens")

    # Insider / reti
    graph_insiders = dati.get("graphInsidersDetected") or 0
    insider_networks = dati.get("insiderNetworks") or []
    num_networks = len(insider_networks)

    # Rischi testuali di RugCheck (cerchiamo bundle/sniper/insider)
    risks = dati.get("risks") or []
    rischi_testuali = []
    for r in risks:
        nome_rischio = (r.get("name") or "").lower()
        desc = (r.get("description") or "").lower()
        if any(k in nome_rischio or k in desc for k in ["insider", "bundle", "sniper", "wash", "coordinated"]):
            rischi_testuali.append(r.get("name") or r.get("description") or "Segnale sospetto")

    # ========== CALCOLO RISCHIO ==========
    rischi = 0
    avvisi = []

    # Score RugCheck
    if score >= 1000:
        rischi += 4
        avvisi.append(f"Score RugCheck molto alto ({score})")
    elif score >= 500:
        rischi += 3
        avvisi.append(f"Score RugCheck alto ({score})")
    elif score >= 200:
        rischi += 2
        avvisi.append(f"Score RugCheck medio-alto ({score})")
    elif score >= 50:
        rischi += 1
        avvisi.append(f"Score RugCheck un po' elevato ({score})")

    # Autorità
    if mint_authority is not None:
        rischi += 3
        avvisi.append("Mint Authority ancora attiva")
    if freeze_authority is not None:
        rischi += 2
        avvisi.append("Freeze Authority ancora attiva")

    # Holder
    if percentuale_top > 50:
        rischi += 2
        avvisi.append("Alta concentrazione holder")
    elif percentuale_top > 35:
        rischi += 1
        avvisi.append("Concentrazione holder media-alta")

    # Liquidità
    if lp_locked_pct is not None:
        if lp_locked_pct < 50:
            rischi += 2
            avvisi.append("Poca liquidità bloccata")
        elif lp_locked_pct < 90:
            rischi += 1
            avvisi.append("Liquidità solo parzialmente bloccata")
    else:
        rischi += 1
        avvisi.append("Dati liquidità non disponibili")

    # Creator
    if creator_tokens is None:
        avvisi.append("Dati storia creator non disponibili")
        rischi += 1
        testo_creator = "Dati non disponibili"
    else:
        numero_token = len(creator_tokens)
        testo_creator = f"{numero_token} token precedenti"
        if numero_token >= 8:
            rischi += 2
            avvisi.append("Creator molto attivo in passato")
        elif numero_token >= 3:
            rischi += 1
            avvisi.append("Creator con diversi token precedenti")

    # Insider / Bundle / Sniper
    if graph_insiders >= 10:
        rischi += 3
        avvisi.append(f"Molti insider rilevati ({graph_insiders})")
    elif graph_insiders >= 3:
        rischi += 2
        avvisi.append(f"Insider rilevati ({graph_insiders})")
    elif graph_insiders >= 1:
        rischi += 1
        avvisi.append(f"Qualche insider rilevato ({graph_insiders})")

    if num_networks >= 2:
        rischi += 2
        avvisi.append(f"Più reti di insider rilevate ({num_networks})")
    elif num_networks == 1:
        rischi += 1
        avvisi.append("Rete di insider rilevata")

    if insider_in_top >= 3:
        rischi += 2
        avvisi.append(f"Diversi insider tra i top holder ({insider_in_top})")
    elif insider_in_top >= 1:
        rischi += 1
        avvisi.append(f"Insider presenti tra i top holder ({insider_in_top})")

    for rt in rischi_testuali[:3]:
        avvisi.append(f"Segnale RugCheck: {rt}")
        rischi += 1

    # Livello finale
    if rischi == 0:
        livello_rischio = "BASSO"
    elif rischi <= 2:
        livello_rischio = "MEDIO-BASSO"
    elif rischi <= 5:
        livello_rischio = "MEDIO"
    else:
        livello_rischio = "ALTO"

    # --- DexScreener ---
    market_cap = None
    volume_24h = None
    variazione_24h = None
    liquidita = None
    lettura_mercato = "Dati di mercato non disponibili"

    try:
        url_dex = f"https://api.dexscreener.com/latest/dex/tokens/{mint}"
        risposta_dex = requests.get(url_dex, timeout=10)
        if risposta_dex.status_code == 200:
            dati_dex = risposta_dex.json()
            pairs = dati_dex.get("pairs") or []
            if pairs:
                pair = max(pairs, key=lambda x: (x.get("liquidity", {}) or {}).get("usd", 0) or 0)
                market_cap = pair.get("marketCap") or pair.get("fdv")
                volume_24h = (pair.get("volume") or {}).get("h24")
                variazione_24h = (pair.get("priceChange") or {}).get("h24")
                liquidita = (pair.get("liquidity") or {}).get("usd")

                if variazione_24h is not None:
                    vol_testo = ""
                    if volume_24h and volume_24h > 50000:
                        vol_testo = " con volume interessante"
                    elif volume_24h and volume_24h > 10000:
                        vol_testo = " con volume moderato"
                    else:
                        vol_testo = " ma volume ancora basso"

                    if variazione_24h >= 30:
                        lettura_mercato = f"Forte movimento al rialzo nelle ultime 24h{vol_testo}."
                    elif variazione_24h >= 10:
                        lettura_mercato = f"Momentum positivo nelle ultime 24h{vol_testo}."
                    elif variazione_24h >= -10:
                        lettura_mercato = f"Prezzo abbastanza stabile nelle ultime 24h{vol_testo}."
                    elif variazione_24h >= -30:
                        lettura_mercato = f"Momentum negativo nelle ultime 24h{vol_testo}."
                    else:
                        lettura_mercato = f"Forte ribasso nelle ultime 24h{vol_testo}."
    except:
        pass

    var_testo = f"{variazione_24h:.1f}%" if isinstance(variazione_24h, (int, float)) else "Non disponibile"

    # Testo insider
    if graph_insiders == 0 and num_networks == 0 and insider_in_top == 0:
        testo_insider = "Nessun forte segnale di insider/bundle rilevato"
    else:
        testo_insider = f"Insider rilevati: {graph_insiders} | Reti: {num_networks} | Nei top 10: {insider_in_top}"

    messaggio = f"""🔍 *Analisi Token*

*Nome:* {nome}
*Simbolo:* {simbolo}
*Score RugCheck:* {score}

*=== RISCHI ===*
• Mint: {"Rinunciata ✅" if mint_authority is None else "ATTIVA ⚠️"}
• Freeze: {"Rinunciata ✅" if freeze_authority is None else "ATTIVA ⚠️"}
• Primi 10 holder: {percentuale_top:.1f}%
• LP bloccata: {f"{lp_locked_pct:.1f}%" if lp_locked_pct is not None else "Non disponibile"}
• Creator: {testo_creator}
• Insider/Bundle: {testo_insider}

*RISCHIO: {livello_rischio}* (punti: {rischi})

*=== MERCATO (ultime 24h) ===*
• Market Cap: {formatta_numero(market_cap)}
• Volume 24h: {formatta_numero(volume_24h)}
• Variazione prezzo: {var_testo}
• Liquidità: {formatta_numero(liquidita)}

*Lettura del momento:*
{lettura_mercato}

⚠️ *Questa non è una previsione del futuro.*
"""

    if avvisi:
        messaggio += "\n*Segnali rilevati:*\n"
        for avviso in avvisi:
            messaggio += f"• {avviso}\n"

    messaggio += "\n_Aiuto automatico. Fai sempre le tue ricerche._"
    return messaggio

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != MIO_ID:
        await update.message.reply_text("Non sei autorizzato a usare questo bot.")
        return
    await update.message.reply_text(
        "Ciao! Bot privato per analisi memecoin Solana.\n\nInviami l'indirizzo di un token."
    )

async def gestisci_messaggio(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != MIO_ID:
        await update.message.reply_text("Non sei autorizzato a usare questo bot.")
        return

    mint = update.message.text.strip()
    await update.message.reply_text("Sto analizzando rischi + mercato + insider, attendi...")
    risultato = analizza_token(mint)
    await update.message.reply_text(risultato, parse_mode="Markdown")

def main():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, gestisci_messaggio))
    print("Bot aggiornato avviato... premi Ctrl+C per fermarlo")
    app.run_polling()

if __name__ == "__main__":
    main()