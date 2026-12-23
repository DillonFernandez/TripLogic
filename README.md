<div align="center">
  <img src="lib/assets/images/startup/app_icon.png" width="160" height="160" alt="Trip Logic application icon">

  <h1>Trip Logic</h1>

  <p><strong>Conversational, constraint-aware travel discovery and day planning for Sri Lanka.</strong></p>

![Flutter](https://img.shields.io/badge/Flutter-02569B?style=flat&logo=flutter&logoColor=white)
![Dart](https://img.shields.io/badge/Dart-0175C2?style=flat&logo=dart&logoColor=white)
![Python](https://img.shields.io/badge/Python-3776AB?style=flat&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat&logo=fastapi&logoColor=white)
![Firebase](https://img.shields.io/badge/Firebase-DD2C00?style=flat&logo=firebase&logoColor=white)

</div>

<div align="center">

[Overview](#overview) | [Implemented Features](#implemented-features) | [Architecture and Flow](#architecture-and-flow) | [Technology Stack](#technology-stack) | [Project Structure](#project-structure)

</div>

---

## Overview

Trip Logic is an Android application for conversational travel discovery and single-day planning in Sri Lanka. Travellers describe a trip, refine it over multiple messages, confirm the resulting plan, and receive grouped place recommendations. They can select stops and build a timed route within an available travel window.

## Implemented Features

- **Trip interpretation.** Context-aware questions and targeted corrections preserve unrelated facts across messages. Date validation uses Sri Lankan local time and the supported 14-day window.
- **Location and GPS.** Sri Lankan boundary checks, clarification of ambiguous matches, verification of venues and landmarks, and traveller-initiated Android location with permission and settings recovery.
- **Discovery and preferences.** Independent attraction, restaurant and hotel groups support food, accommodation, activity and traveller preferences. Ranking explanations distinguish known provider evidence from attributes that could not be verified.
- **Recommendations and selections.** Each group initially shows up to three ranked results. Travellers can request more results, select places by name or position, and add, remove, replace or retain selections.
- **Single-day routing.** Selected and required stops, verified start and end points, visit durations, buffers and route travel contribute to the schedule. Inline warnings explain time overruns and support traveller-directed corrections.
- **Forecasts and hotel bases.** Forecasts cover available dates in the confirmed trip period and inform existing single-day scheduling. Verified, externally booked accommodation can serve as a planning base with associated stay details.
- **Accounts and saved chats.** Firebase email/password registration, login, logout and password recovery. Saved chats support search by stable conversation identity, reload of structured context, and restoration of recommendation cards, routes, itineraries, warnings and request outcomes.

## Architecture and Flow

```mermaid
flowchart LR
    C[Flutter Android] -->|Firebase ID token and chat turn| API[FastAPI]
    C <-->|profiles and saved chats| DB[(Cloud Firestore)]
    API -->|verify token| AUTH[Firebase Authentication]
    API <-->|context and transactional responses| DB
    API --> AI[OpenAI structured interpretation]
    API --> PLACES[Overture Maps and OpenStreetMap]
    API --> GEO[Open-Meteo geocoding]
    C -->|weather the server asks for| WX[Open-Meteo weather]
    API --> ROUTES[OpenRouteService matrix]
```

1. Flutter records a pending chat turn and submits it to `POST /conversation/turn` with the Firebase ID token and expected context revision.
2. FastAPI authenticates the request and checks ownership and request state. It uses structured OpenAI output where needed, then validates actions and applies supported changes in backend code.
3. The conversation asks for missing or ambiguous details and shows a summary. Guarded planning operations require acceptance of the current summary.
4. Approved operations use provider evidence to retrieve, rank or page recommendations and build feasible single-day routes. Unavailable route or forecast evidence is reported explicitly.
5. Firestore transactions preserve context revisions and turn results. Flutter restores the saved chat and reconciles pending or failed requests on return.

### Integration responsibilities

| Integration | Responsibility |
| --- | --- |
| Firebase Authentication and Cloud Firestore | Email/password identity, authenticated chat reads and writes, profiles, context revisions and durable turn results |
| OpenAI | Structured interpretation of traveller messages. Backend validation governs accepted actions and state changes. |
| Open-Meteo Geocoding | Locality lookup. The backend checks Sri Lankan country membership using the bundled boundary data. |
| Overture Maps and OpenStreetMap | Venue and landmark search and provider evidence for recommendations |
| Open-Meteo Forecast | Loaded by the phone, never by the server. The phone collects lookups from `POST /weather/relay` during a chat turn, covering today and the next 14 days. Hourly forecast evidence and available coverage across confirmed trip dates, used in single-day timing |
| OpenRouteService Matrix | Travel times and distances between verified coordinates, used to assess timing and order stops |

The conversation accepts up to 20 request groups and up to 19 requested recommendations per group. It can evaluate up to eight candidates for a single-day itinerary of up to five stops. When a trip exceeds those limits or provider evidence is missing, the app can report the limit or ask the traveller to narrow the request.

## Technology Stack

| Area | Technology |
| --- | --- |
| Mobile | Flutter, Dart, Material 3, Android Gradle and Kotlin |
| Backend | Python, FastAPI, Uvicorn, Pydantic and HTTPX |
| Identity and storage | Firebase Authentication, Cloud Firestore and Firebase Admin SDK |
| Language interpretation | OpenAI Responses API with structured parsing |
| Travel data | Overture Maps and OpenStreetMap, Open-Meteo Geocoding and Forecast, OpenRouteService Matrix |
| Device services | Android foreground location through the Flutter client, local preferences for app settings |

The verified development configuration sets `OPENAI_MODEL=gpt-6-luna` (GPT-6 Luna). The backend reads `OPENAI_MODEL` and defaults to `gpt-5-mini` when the setting is omitted. Package declarations and pins are in [pubspec.yaml](pubspec.yaml), [pubspec.lock](pubspec.lock) and [backend/requirements.txt](backend/requirements.txt).

## Project Structure

```text
android/                  Android host, permissions, Gradle and resources
backend/app/              FastAPI, conversation workflow, providers and itinerary logic
backend/app/data/         Sri Lanka boundary geometry and attribution
backend/tests/            Backend contract and regression tests
lib/models/               Typed conversation, context and recommendation models
lib/pages/                Onboarding, authentication, chat and profile screens
lib/services/             Authenticated API, Firestore and device-location services
lib/widgets/              Recommendation presentation
test/                     Existing Flutter widget test
firebase.json             Firebase tooling configuration
firestore.rules           Firestore access rules
run_trip_logic.ps1        Windows emulator development launcher
```

## Local Development

Use Flutter with a Dart SDK compatible with the `^3.12.2` constraint in `pubspec.yaml`, Android SDK tooling with Java 17, and Python with virtual environment support. Set up a Firebase development project with Email/Password Authentication and Firestore.

1. In `backend/`, create a virtual environment and install `requirements.txt`.
2. Set `FIREBASE_CREDENTIALS_PATH`, `OPENAI_API_KEY` and `OPENROUTESERVICE_API_KEY` in a local `backend/.env` or in the hosting environment. Set `OPENAI_MODEL` explicitly for the intended configuration. Keep secrets and Firebase Admin credentials outside version control. The [two Sri Lanka indexes and licence notices](backend/data/places-20261222/README.md) ship with the backend. Leave `OVERTURE_INDEX` and `OSM_INDEX` unset to use this pair.
3. Provide the ignored FlutterFire configuration files `lib/firebase_options.dart` and `android/app/google-services.json` for the same Firebase project used by the backend.
4. Start FastAPI from `backend/`, then start Flutter from the repository root.

```powershell
# From backend/
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# From the repository root in another terminal
flutter pub get
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000
```

Check the local API at `http://127.0.0.1:8000/health`. For a physical Android device, set up `adb -s <device-id> reverse tcp:8000 tcp:8000` and run Flutter against `http://127.0.0.1:8000`. The checked-in launcher is configured for the standard emulator. Local HTTP is for debug development.

## Implementation Status

The December 1, 2026 functional verification recorded **14 implementation batches, 41 work packages and 95 mapped requirements** passing in the approved scope. A debug build ran on a physical Samsung Galaxy A54. The verification combined live provider responses and Firestore readback with separately identified controlled cases.

After all **23 previously removed regression test files** were restored, fresh automated runs reproduced **266 backend and 22 Flutter passes** in the approved test selection. The physical Samsung Galaxy A54 results above come from the earlier device verification. This verification covers the approved implementation scope. Release signing, deployment and production safeguards remain separate.

## Scope

Planning is limited to Sri Lanka and single-day itineraries. Multi-date forecast coverage supports trip context. Existing external hotel bookings serve as planning input only. Bookings, reservations, payments, new account methods and room inventory are outside scope. Android release signing and deployment configuration require separate work. Chat corrections use new messages.

---

## Contact Information

**Developer**: Dillon Fernandez<br>
**Email**: dillonfernandez@gmail.com<br>
**Institution**: APIIT

---

<div align="center">
  <p><strong>Disclaimer</strong></p>
  <p><em>This is an academic project developed for educational purposes and is not intended for commercial use.</em></p>
</div>
