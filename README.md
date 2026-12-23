<div align="center">
  <img src="lib/assets/images/startup/app_icon.png" width="160" height="160" alt="Trip Logic application icon">

  <h1>Trip Logic</h1>

  <p><strong>Conversational, constraint-aware travel discovery and day planning for Sri Lanka.</strong></p>

![Flutter](https://img.shields.io/badge/Flutter-02569B?style=flat&logo=flutter&logoColor=white)
![Python](https://img.shields.io/badge/Python-3776AB?style=flat&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat&logo=fastapi&logoColor=white)
![Firebase](https://img.shields.io/badge/Firebase-DD2C00?style=flat&logo=firebase&logoColor=white)
![OpenAI](https://img.shields.io/badge/OpenAI-412991?style=flat)

Trip Logic is an Android app that plans trips in Sri Lanka through conversation. Travellers describe a trip in their own words, confirm a summary, choose from recommended places, and receive a timed itinerary.

The project has two parts: a Flutter client in the repository root and a FastAPI service in `backend/`.

[Features](#features) | [Technology stack](#technology-stack) | [Architecture](#architecture) | [Getting started](#getting-started) | [Limitations](#limitations)

</div>

---

## Features

- **Conversational planning.** The app asks for missing details, accepts corrections, and searches only after the traveller confirms the trip summary. Sent messages can be edited.
- **Recommendations.** Attractions, restaurants and hotels are ranked in groups, with reasons and any request that could not be verified. Each group shows up to three places at first, and more on request.
- **Itineraries.** Single-day and multi-day plans use visit lengths, travel times, buffers, fixed places and hotel stays. Finished routes can open in Google Maps.
- **Weather.** Forecasts for today and the next 14 days inform plans and answer weather questions.
- **Location.** Place names are checked against Sri Lanka's boundary. The phone's location is used only when the traveller asks for it.
- **Preferences.** Travellers can manage likes and dislikes and choose whether the app learns from their choices.
- **Accounts.** Email and password sign-in, password reset, profile details, light and dark themes, saved chats with search, and in-app account deletion.

## Technology stack

| Area                 | Technology                                                   |
| -------------------- | ------------------------------------------------------------ |
| Mobile app           | Flutter, Dart, Material 3, Kotlin                            |
| Backend              | Python, FastAPI, Pydantic, Uvicorn, HTTPX                    |
| Accounts and storage | Firebase Authentication, Cloud Firestore                     |
| Language model       | OpenAI Responses API                                         |
| Places               | Overture Maps and OpenStreetMap data in local SQLite indexes |
| Towns and weather    | Open-Meteo                                                   |
| Travel times         | OpenRouteService                                             |

Exact versions are in [pubspec.yaml](pubspec.yaml), [pubspec.lock](pubspec.lock) and [backend/requirements.txt](backend/requirements.txt).

### AI and data services

- **OpenAI** reads messages, suggests chat titles and words weather answers. Requests are sent with `store=False`. Travel facts in its wording are removed when no trusted source supports them.
- **Overture Maps and OpenStreetMap** provide the places. See [the index notes](backend/data/places-20261222/README.md) for sources, licences and rebuild steps.
- **OpenRouteService** covers driving, walking, cycling and wheelchair routes.
- **Research models** in `backend/app/ml` are fixed exports for controlled demonstrations. They do not affect ordinary accounts. See [their notes](backend/app/ml/FYP.md).

## Architecture

```mermaid
flowchart LR
    App[Flutter app] -->|ID token and message| API[FastAPI backend]
    App <-->|profile and chats| DB[(Cloud Firestore)]
    App -->|requested forecasts| Weather[Open-Meteo forecast]
    API -->|verify token| Auth[Firebase Authentication]
    API <-->|chat state and replies| DB
    API --> AI[OpenAI]
    API --> Places[(Local place indexes)]
    API --> Towns[Open-Meteo geocoding]
    API --> Routes[OpenRouteService]
```

A chat message is handled in these steps:

1. The app saves the message in Firestore and sends it to `POST /conversation/turn` with a Firebase ID token.
2. The backend verifies the token, loads the chat, and asks OpenAI for a structured reading of the message.
3. Backend code validates that reading and updates the trip details. The model does not choose places, routes or facts.
4. When details are missing, the backend asks for them. When the trip is complete, it shows a summary to confirm.
5. After confirmation, it finds and ranks places, checks routes, and builds the itinerary.
6. The reply is saved in a Firestore transaction, so a repeated request returns the same result.

The phone loads forecasts itself. While a message is being processed, it collects the places and dates it needs from `POST /weather/relay` and sends the results back.

### Project structure

```text
android/              Android project, permissions and signing setup
backend/app/          API, conversation logic, recommendations and itineraries
backend/app/data/     Sri Lanka boundary data
backend/app/ml/       Fixed research models and their notes
backend/data/         Place indexes and licence notices
backend/tools/        Scripts that rebuild the place indexes
lib/models/           Chat, trip and recommendation models
lib/pages/            Welcome, sign-in, chat and profile screens
lib/services/         API, Firestore, location and weather access
lib/theme/            Colours and themes
lib/widgets/          Shared interface components
research/             Ranking studies and notebooks
firestore.rules       Database access rules
```

### Backend API

Every endpoint except `/health` requires a Firebase ID token in the `Authorization: Bearer` header.

| Method and path                                  | Purpose                           |
| ------------------------------------------------ | --------------------------------- |
| `GET /health`                                    | Service status                    |
| `GET /auth/me`                                   | Signed-in user                    |
| `POST /conversation/turn`                        | Send or edit a chat message       |
| `POST /conversation/chats/{chat_id}/delete`      | Delete a chat                     |
| `POST /conversation/chats/{chat_id}/resume-edit` | Finish an interrupted edit        |
| `POST /weather/relay`                            | Exchange forecasts with the phone |
| `GET`, `POST /traveller-preferences`             | Read or change saved preferences  |
| `POST /account/delete`                           | Delete the account and its data   |
| `GET /locations/search`, `GET /places/search`    | Search towns and places           |
| `POST /routes/matrix`                            | Travel times and distances        |
| `POST /recommendations/generate`                 | Ranked recommendations            |

### Database

Cloud Firestore stores each traveller's data under `users/{uid}`, including the profile, chats, messages and preferences. Saved recommendation pages are in `conversationRecommendationPages`, which only the backend can access. [firestore.rules](firestore.rules) limits travellers to their own data and reserves trip details and assistant replies for the backend.

## Getting started

### Prerequisites

- Flutter 3.44 or later with Dart 3.13 or later (developed with Flutter 3.47.8)
- Android SDK and JDK 17 or later
- Python (developed with 3.15)
- A Firebase project with Email/Password sign-in and Cloud Firestore
- API keys for OpenAI and OpenRouteService

### 1. Configure Firebase

Register an Android app in Firebase and add these files. Both are ignored by Git.

- `lib/firebase_options.dart`, created by `flutterfire configure`
- `android/app/google-services.json`

Download a service account key for the backend and keep it out of version control. Deploy the access rules to your own project with the Firebase CLI:

```powershell
firebase deploy --only firestore:rules --project <your-project-id>
```

### 2. Configure the backend

Create `backend/.env`:

```dotenv
FIREBASE_CREDENTIALS_PATH=<path to the service account JSON file>
OPENAI_API_KEY=<your key>
OPENROUTESERVICE_API_KEY=<your key>
OPENAI_MODEL=gpt-6-luna
```

| Variable                      | Required | Purpose                                                                                         |
| ----------------------------- | -------- | ----------------------------------------------------------------------------------------------- |
| `FIREBASE_CREDENTIALS_PATH`   | Yes      | Service account file. Use an absolute path, or one relative to the folder the server starts in. |
| `OPENAI_API_KEY`              | Yes      | Access to OpenAI                                                                                |
| `OPENROUTESERVICE_API_KEY`    | Yes      | Access to route calculations                                                                    |
| `OPENAI_MODEL`                | No       | Model name. The default is `gpt-6-luna`.                                                        |
| `APP_NAME`, `ENVIRONMENT`     | No       | Labels returned by the health check                                                             |
| `OVERTURE_INDEX`, `OSM_INDEX` | No       | Alternative place indexes, relative to `backend/`                                               |

### 3. Run the backend

From `backend/`:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/health` to check that it is running. Interactive API documentation is at `/docs`.

### 4. Run the app

From the repository root, with the Android emulator:

```powershell
flutter pub get
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000
```

With a connected Android phone:

```powershell
adb reverse tcp:8000 tcp:8000
flutter run --dart-define=API_BASE_URL=http://127.0.0.1:8000
```

Without `API_BASE_URL`, the app uses the hosted backend at `https://triplogic.onrender.com`. Plain HTTP works only in debug builds.

### Building for Android

For a local release build signed with the debug key:

```powershell
flutter build apk --release --android-project-arg=tripLogicLocalVerification=true
```

The APK is written to `build/app/outputs/flutter-apk/app-release.apk`. This build is for testing and cannot be published.

For a build signed with your own key, create `android/key.properties` with `storeFile` (relative to `android/`), `storePassword`, `keyAlias` and `keyPassword`, then run `flutter build appbundle --release`. Keep the key and this file out of version control. A release build stops if the file is missing.

### Checks and testing

```powershell
flutter analyze
```

The repository does not currently include automated tests. The last test suite is in the Git history at commit `f309f34`. To restore it:

```powershell
git checkout f309f34 -- test backend/tests backend/integration_tests pubspec.yaml pubspec.lock
```

After restoring it, run `flutter pub get` and `flutter test` from the repository root. The tests in `backend/integration_tests` need the Firebase emulators.

## Limitations

- Trips must be in Sri Lanka, last up to 14 days, and end no later than 14 days from today.
- A plan can include up to five stops a day. Route requests are limited to 20 locations.
- The app does not make bookings or payments, and it does not provide opening hours.
- Only Android is configured. Google and Facebook sign-in are shown but not connected.

### Data licences and research

Place and boundary data keep their own licences. See [the place data notices](backend/data/places-20261222/README.md) and [the boundary notice](backend/app/data/sri_lanka.NOTICE.txt). The ranking studies are described in [research/ML.md](research/ML.md).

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
