# Festival dates and where they come from

The festival alert uses only the dates in `backend/app/data/festivals.json`. Each date was checked by hand on 26 Dec 2026 against an official Government of India holiday list. No date is calculated or guessed. Code warns only about festivals you choose; it never assumes your religion or region.

## Sources

| Key | Document | Link |
|---|---|---|
| `dopt_2027` | DoPT Office Memorandum F.No.12/2/2023-JCA, dated 16 July 2026: "Holidays to be observed in Central Government Offices during the year 2027". Annexure I lists the holidays; Annexure II lists the restricted holidays. This is the copy the Department of Posts forwarded with letter No. Y-21/2/2026-PE-II-DOP, dated 8 Sep 2026. | [utilities.cept.gov.in](https://utilities.cept.gov.in/dop/pdfbind.ashx?id=15435) |
| `dopt_2026_gazetted` | List of gazetted holidays for 2026 in Central Government offices in Uttarakhand, made "as per" DoPT O.M. F.No.12/2/2023-JCA of 3 July 2025 (CGEWCC Dehradun, 21 Nov 2025) | [dfe.gov.in](https://dfe.gov.in/uploads/documents/list-of-gazetted-holidays-2026.pdf) |
| `dopt_2026_restricted` | List of restricted holidays for 2026 in Central Government offices in Uttarakhand, made "as per" the same O.M. | [dfe.gov.in](https://dfe.gov.in/uploads/documents/list-of-restricted-holiidays-2026.pdf) |

For 2026 we used the Uttarakhand copies, because we could not open the DoPT memorandum of 3 July 2025 itself. The DoPT memorandums say that the festivals and dates in their annexures may not be changed. The only exceptions are Id-ul-Fitr, Id-ul-Zuha, Muharram and Id-e-Milad, which may move after the moon is sighted (2027 memorandum, paragraphs 3.1 and 5).

## Dates

| Festival | 2026 | 2027 | Listed as |
|---|---|---|---|
| New Year | 1 Jan (Thu) | 1 Jan (Fri) | New Year's Day (restricted) |
| Makar Sankranti / Pongal | 14 Jan (Wed) | 14 Jan (Thu) | Makar Sankranti (restricted). In 2026, Magha Bihu/Pongal is listed on the same day; in 2027, Pongal is listed on 15 Jan |
| Holi | 4 Mar (Wed) | 23 Mar (Tue) | Holi (gazetted) |
| Eid (Id-ul-Fitr) | 21 Mar (Sat) | 10 Mar (Wed) | Id-ul-Fitr (gazetted). May move by a day after the moon is sighted |
| Onam | 26 Aug (Wed) | 12 Sep (Sun) | Onam or Thiru Onam Day (restricted) |
| Durga Puja | 19 Oct (Mon) | 7 Oct (Thu) | Dussehra (Mahashtami) (restricted) |
| Diwali | 8 Nov (Sun) | 29 Oct (Fri) | Diwali (Deepavali) (gazetted) |
| Christmas | 25 Dec (Fri) | 25 Dec (Sat) | Christmas Day (gazetted) |

To add a year, add a date to each festival in `festivals.json`, with the source it came from, and add that source to the table above.
