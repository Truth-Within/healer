# Uganda Regulatory Research

**Status: desk research from public web sources, December 2026. Not legal advice.** Every item below must be
confirmed by a Ugandan health-law and data-protection lawyer and, where noted, directly with the regulator before
HEALER handles real patients. Confidence: **High** = statute or regulator's own site; **Medium** = reputable
secondary source; **Low** = single news report or unclear date.

## 1. Who licenses health professionals

| Profession | Regulator | Basis | Confidence |
|---|---|---|---|
| Medical doctors, dentists | Uganda Medical and Dental Practitioners Council (UMDPC) — [umdpc.ug](https://umdpc.ug) | Medical and Dental Practitioners Act | High |
| Nurses, midwives | Uganda Nurses and Midwives Council (UNMC) — [unmc.ug](https://unmc.ug) | Nurses and Midwives Act | High |
| Allied health professionals (clinical officers, lab, radiography, etc.) | Allied Health Professionals Council (AHPC) — [ahpc.ug](https://ahpc.ug) | Allied Health Professionals Act, Cap. 268 ([ULII](https://ulii.org/en/akn/ug/act/statute/1996/11/eng)) | High |
| Pharmacists | Pharmacy Board (Pharmacy and Drugs Act); drug outlets licensed by the National Drug Authority | Pharmacy and Drugs Act / NDA Act | Medium |

- A **2023 bill** proposed merging the councils into a single Uganda Health Regulatory Council
  ([Parliament CMIS](https://cmis.parliament.go.ug/cmis/views/76f7bcad-65c2-4d36-b7bc-ad65c2fd367a%253B1.0)). I could
  not confirm whether it has been enacted. **Low** — the regulator table in the database is data, so a merger is a
  data change, not a code change.
- A **July 2026** report says the Ministry of Health ordered the AHPC to stop licensing drug shops, as premises
  licensing rests with the NDA ([CLEAR](https://www.clearhq.org/news/uganda-clarity-on-authority-to-license-drug-shops-7-1-26)).
  **Medium.**

**Implementation consequence.** `regulators` is seeded with UMDPC, UNMC, AHPC and the Pharmacy Board. Each
professional licence references a regulator, a registration number, and evidence.

## 2. Verifying a licence
- The councils use an online registration and licensing system, **ehealthlicense.go.ug**
  ([IntraHealth](https://intrahealth.org/vital/web-based-system-ugandan-professional-council-encourages-accountability-and-quality-control)).
  I found **no public verification API or public register search** for human-health professionals (a veterinary
  equivalent exists). **Medium.**
- **Consequence:** HEALER verification is a human workflow: a verifier checks the uploaded licence and contacts the
  council where needed, then records the decision and reason. There is **no automated regulator integration** and the
  product never claims one. Before launch: agree a verification procedure with each council (written confirmation,
  bulk register access or a data-sharing agreement).

## 3. Health facilities
Facility licensing involves the Ministry of Health and, for some facility types, the councils (e.g. UMDPC for
private clinics). The exact licensing route by facility type was **not confirmed** (**Low**). HEALER therefore
shows a facility as verified only after a verifier records the evidence reviewed; facility types are data.

## 4. Telemedicine
- UMDPC's registrar has been reported saying there is **no law governing telemedicine** in Uganda and calling it a
  grey area ([The Independent](https://www.independent.co.ug/doctors-divided-on-uganda-medical-council-tough-stance-on-telemedicine/);
  undated). The Ministry has a Health Information and Digital Health Strategic Plan 2020/21–2024/25 and pilots in
  regional referral hospitals. **Low–Medium.**
- **Consequence:** HEALER does not host video or audio sessions. `video` and `audio` are booking types only: the
  professional can attach an external meeting link to a confirmed appointment, and the web and mobile apps state that
  HEALER does not host the call. Obtain UMDPC guidance on remote consultations before launch.

## 5. Data protection
- **Data Protection and Privacy Act 2019** ([ULII](https://www.ulii.org/akn/ug/act/2019/9)): health status and medical
  records are *special personal data* (s.9) and may not be processed unless an exception applies (e.g. consent,
  medical purposes by a person under a duty of confidentiality). **High.**
- **Registration**: the Data Protection and Privacy Regulations 2021, reg. 13 require data collectors, processors and
  controllers to register with the Personal Data Protection Office (PDPO), renewed annually
  ([Cliffe Dekker Hofmeyr](https://www.cliffedekkerhofmeyr.com/en/news/publications/2025/Sectors/Technology-Communications/technology-and-communications-alert-13-august-to-register-or-not-to-register-the-ugandan-personal-data-protection-offices-decision-on-the-registration-of-data-controllers);
  [DataGuidance](https://www.dataguidance.com/notes/uganda-data-protection-overview)). **Medium–High.**
- **Cross-border transfer** (s.19) is restricted; the PDPO has reportedly clarified that prior approval per transfer is
  not required, but transfers need a lawful basis such as consent or adequate protection. **Medium.** This matters for
  cloud hosting outside Uganda and for cloud AI providers.
- No separate health-data regulations were found. **Low** (absence of evidence).

## 6. Emergency numbers

| Number | Service | Confidence |
|---|---|---|
| 112 (mobile) / 999 | Uganda Police National Emergency Call Centre | Medium |
| 911 | still referenced in some coverage as the police line | Low |
| 912 | Ministry of Health national ambulance line, reported as being rolled out (Arua call centre) | Medium–Low |

Sources: [Monitor — Arua dispatch centre](https://www.monitor.co.ug/uganda/news/national/govt-commissions-ambulance-call-and-dispatch-centre-in-arua-5676868),
[New Vision](https://www.newvision.co.ug/news/1442710/health-ministry-deploys-standby-ambulances-feastive-season).

**Consequence:** the emergency message shows 112/999, mentions 912 with "confirm locally", and states that HEALER does
not dispatch ambulances. Numbers are configuration (`HEALER_EMERGENCY_CONTACTS`), so they can be corrected without a
release. Confirm with the Ministry of Health and UCC before launch.

## 7. Payments
Mobile-money collection requires a contract with a licensed payment service provider or aggregator under the
National Payment Systems Act 2020 (Bank of Uganda). **Not researched in depth** — no live provider is integrated and
only the sandbox exists.

## 8. Medical advice and AI
No Uganda-specific rule on AI health assistants was found. Healer AI is designed as navigation and education only:
it does not diagnose or prescribe, escalates emergencies deterministically, and cites its information sources. Its
knowledge base needs review by a licensed Ugandan clinician before launch.

## Open questions for counsel and regulators
1. Lawful basis for processing special personal data in each flow; wording of consent.
2. PDPO registration scope and whether HEALER is controller, processor, or both, per flow.
3. Permissibility of hosting and AI processing outside Uganda; required safeguards.
4. Whether listing professionals and booking constitutes "practice" or advertising subject to council rules.
5. Licence verification access arrangements with UMDPC, UNMC, AHPC and the Pharmacy Board.
6. Medical-record retention periods and patient access rules.
7. Rules for home visits and remote consultations.
