fecha_registro = datetime.now().strftime("%d/%m/%Y")
                filas_para_sheet = []
                for item in datos.get("analisis", []):
                    filas_para_sheet.append([
                        nombre_definitivo,
                        fecha_doc,
                        periodico,
                        item.get("cofradia", "General"),
                        item.get("resumen", ""),
                        item.get("anecdota", ""),
                        int(item.get("valoracion", 5)),
                        "SIN USAR",
                        f"BOT ({fecha_registro})"   # <-- Columna I: marca del bot
                    ])

                sheets_svc.spreadsheets().values().append(
                    spreadsheetId=SHEET_ID,
                    range=f"'{PESTANA_DATOS}'!A:I",  # <-- Rango ampliado de A a I
                    valueInputOption="USER_ENTERED",
                    body={'values': filas_para_sheet}
                ).execute()
