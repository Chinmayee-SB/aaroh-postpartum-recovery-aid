# Demo discharge papers (synthetic)

Three ready-made cases to upload on **New discharge** in the dashboard. Every page is invented and
watermarked "SYNTHETIC – NOT A REAL PATIENT". They are copies of eval cases 08, 17 and 04
(`../cases/`), which Gemini read correctly in the Phase 8 eval.

Upload **both photos** of a case together (summary + prescription). Use a synthetic number,
not a real phone, unless you want her messages on WhatsApp.

| Folder | Name | Mobile | What the demo shows |
|---|---|---|---|
| `1_sahana_c_section` | Sahana | 00000 00011 | C-section, 7 medicines (antibiotic, painkillers, iron, calcium). Suture removal date is already past; the 6-week check-up is 12 Jan 2027. |
| `2_manjula_anaemia_thyroid` | Manjula | 00000 00012 | Assisted delivery, anaemia and hypothyroidism. Levothyroxine "empty stomach", a 5-day antibiotic, wound check on 15 Dec 2026. |
| `3_pooja_diabetes` | Pooja | 00000 00013 | Normal delivery, type 2 diabetes (Metformin). Wound check on 14 Dec 2026 at 10:00. |

Expected plans (what a careful nurse would approve): `../cases/<case>/expected.json`.
