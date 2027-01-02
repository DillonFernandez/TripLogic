<div align="center">
  <img src="lib/assets/images/startup/app_icon.png" width="160" height="160" alt="Trip Logic application icon">

  <h1>Trip Logic</h1>

  <p><strong>Conversational, constraint-aware travel discovery and day planning for Sri Lanka.</strong></p>

![Flutter](https://img.shields.io/badge/Flutter-02569B?style=flat&logo=flutter&logoColor=white)
![Python](https://img.shields.io/badge/Python-3776AB?style=flat&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat&logo=fastapi&logoColor=white)
![Firebase](https://img.shields.io/badge/Firebase-DD2C00?style=flat&logo=firebase&logoColor=white)
![OpenAI](https://img.shields.io/badge/OpenAI-412991?style=flat)

[Features](#features) | [Technology stack](#technology-stack) | [Architecture](#architecture) | [Getting started](#getting-started) | [Limitations](#limitations)

</div>

---

## Features

- **Conversational planning.** The app asks for missing details, accepts corrections, and searches only after the traveller confirms the trip summary. Sent messages can be edited.
- **Recommendations.** Attractions, restaurants and hotels are ranked in groups, with reasons and any request that could not be verified. Accessibility needs are checked against sourced venue records. Each group shows up to three places at first, and more on request.
- **Plan check.** Before the traveller confirms, the assistant points out a plan with too much travel for its days, or a sea activity in an inland town, and suggests what would fit. The traveller may still keep the plan.
- **Itineraries.** Single-day and multi-day plans use selected and fixed places, visit lengths, travel times, buffers, meals, rests and hotel stays. Plans can use a vehicle (car, tuk-tuk, van or truck), a bus with short walks, a motorbike or walking. Finished routes open in Google Maps with the matching mode.
- **Weather.** Forecasts for today and the next 14 days inform plans and answer weather questions.
- **Location.** Place names are checked against Sri Lanka's boundary. The phone's location is used only when the traveller asks for it.
- **Preferences.** Travellers can manage likes and dislikes, ask the app to remember or forget facts about them, choose whether it learns from their choices, and choose whether saved preferences are used without asking first.
- **Shared choices.** Travellers can agree to share the kinds of attraction they choose or turn down, to train and test the ranking. This is off by default, stored under a random code, and deleted when they turn it off or delete their account.
- **Accounts.** Email and password sign-in, password reset, profile details, light and dark themes, saved chats that can be searched, renamed, pinned and deleted, and in-app account deletion.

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

App versions are in [pubspec.yaml](pubspec.yaml) and [pubspec.lock](pubspec.lock). [backend/requirements.txt](backend/requirements.txt) fixes the exact version of every backend package.

### AI and data services

- **OpenAI** reads messages, answers general questions, suggests chat titles and words weather answers. Requests are sent with `store=False`. The backend filters unsupported claims, such as prices, ratings and opening hours, from this wording.
- **Overture Maps and OpenStreetMap** provide the places. The indexes are included in this repository. See [the index notes](backend/data/places-20261222/README.md) for sources, licences and rebuild steps.
- **OpenRouteService** covers car, heavy vehicle, walking and wheelchair routes. Tuk-tuk, motorbike and bus times are estimates from car routes. The backend adds time for usual traffic to road routes.
- **Research models** in `backend/app/ml` are fixed exports for controlled demonstrations. They do not affect ordinary accounts. See [their notes](backend/app/ml/FYP.md). A model trained on shared choices may replace the standard order only after it passes [the test rules](research/ML08-v7-protocol.md). None has been trained yet.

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
2. The backend verifies the token, loads the chat, and asks OpenAI for a structured reading of the message. It handles clear confirmations and place choices itself.
3. Backend code validates that reading and updates the trip details. The model does not choose places, routes or facts.
4. When details are missing, the backend asks for them. When the trip is complete, it shows a summary to confirm.
5. After confirmation, it finds and ranks places. Once the traveller has selected places, it checks routes and builds the itinerary.
6. The reply is saved in a Firestore transaction, so a repeated request returns the same result.

The phone loads forecasts itself. While a message is being processed, it collects the places and dates it needs from `POST /weather/relay` and sends the results back.

### Project structure

```text
android/                     Android project, permissions and signing setup
backend/app/                 API, conversation logic, recommendations and itineraries
backend/app/data/            Sri Lanka boundary and the covered destinations
backend/app/ml/              Fixed research models and their notes
backend/app/venue_evidence/  Accessibility records and their sources
backend/data/                Place indexes and licence notices
backend/tools/               Scripts that rebuild the place indexes and export shared choices
lib/assets/                  Fonts and images
lib/models/                  Chat, trip and recommendation models
lib/pages/                   Welcome, sign-in, chat and profile screens
lib/services/                API, Firestore, location and weather access
lib/theme/                   Colours and themes
lib/widgets/                 Shared interface components
research/                    Ranking studies and notebooks
firestore.rules              Database access rules
```

### Backend API

Every endpoint except `/health` requires a Firebase ID token in the `Authorization: Bearer` header. Requests larger than 4 MiB are refused.

| Method and path                                  | Purpose                           |
| ------------------------------------------------ | --------------------------------- |
| `GET /health`                                    | Service status and version        |
| `GET /auth/me`                                   | Signed-in user                    |
| `POST /conversation/turn`                        | Send or edit a chat message       |
| `POST /conversation/chats/{chat_id}/delete`      | Delete a chat                     |
| `POST /conversation/chats/{chat_id}/resume-edit` | Finish an interrupted edit        |
| `POST /weather/relay`                            | Exchange forecasts with the phone |
| `GET`, `POST /traveller-preferences`             | Read or change saved preferences  |
| `GET`, `POST /shared-choices`                    | Ask about a trip and save answers |
| `POST /account/delete`                           | Delete the account and its data   |
| `GET /locations/search`, `GET /places/search`    | Search towns and places           |
| `POST /routes/matrix`                            | Travel times and distances        |
| `POST /recommendations/generate`                 | Ranked recommendations            |

### Database

Cloud Firestore stores each traveller's data under `users/{uid}`, including the profile, chats, messages and preferences. Saved recommendation pages are in `conversationRecommendationPages`, and choices shared with permission are in `sharedChoices` under a random code. Only the backend can access these two and the preferences. [firestore.rules](firestore.rules) limits travellers to their own data and reserves trip details and assistant replies for the backend. The Android backup rules leave out the phone's local copy of the chats and waiting location requests.

## Getting started

### Prerequisites

- Flutter 3.44 or later with Dart 3.13 or later (developed with Flutter 3.47.8)
- Android SDK, JDK 17 or later, and a device or emulator with Android 7.0 or later
- Python 3.13, which the hosted backend uses, or 3.15, which is used for development
- A Firebase project with Email/Password sign-in and Cloud Firestore
- The Firebase CLI and the FlutterFire CLI
- API keys for OpenAI and OpenRouteService

### 1. Configure Firebase

Register an Android app with the package name `com.example.trip_logic` in Firebase and add these files. Both are ignored by Git.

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
| `APP_NAME`                    | No       | Name shown by the health check and the API documentation                                        |
| `ENVIRONMENT`                 | No       | `development` by default. Any other value turns off `/docs`. Render always uses `production`.   |
| `OVERTURE_INDEX`, `OSM_INDEX` | No       | Alternative place indexes, relative to `backend/`. The server does not start if one is missing. |

To turn off the research demonstration, set `TRIP_LOGIC_DISABLE_FYP=1` in the server's environment. It is not read from `backend/.env`.

### 3. Run the backend

From `backend/`:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/health` to check that it is running. Interactive API documentation is at `/docs` in development only. Render deploys the hosted backend from `backend/` on the `main` branch automatically. Its settings are not part of this repository.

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

Without `API_BASE_URL`, the app uses the hosted backend at `https://triplogic.onrender.com`.

### Building for Android

For a local release build signed with the debug key:

```powershell
flutter build apk --release --android-project-arg=tripLogicLocalVerification=true
```

The APK is written to `build/app/outputs/flutter-apk/app-release.apk`. This build is for testing and cannot be published.

For a build signed with your own key, create `android/key.properties` with `storeFile` (relative to `android/`), `storePassword`, `keyAlias` and `keyPassword`, then run `flutter build appbundle --release`. Keep the key and this file out of version control. A release build stops if the file is missing. Replace the placeholder application ID `com.example.trip_logic` before publishing.

### Checks and testing

```powershell
flutter analyze
```

The repository has no automated tests, so check changes by running the app and the backend. An earlier test suite is in the Git history at commit `f309f34`. It was written for older code, and parts of it no longer run with the current version.

## Limitations

- Trips must be in Sri Lanka, last up to 14 days, and end no later than 14 days from today.
- A plan can include up to five stops a day. Route requests are limited to 20 locations.
- The app does not make bookings or payments, and it does not provide opening hours.
- Road times do not include live traffic. Trip Logic has no bus timetables, and Google Maps Transit can also show trains. Accessibility records cover only a few venues.
- Replies depend on outside services and often take more than three seconds.
- Only Android is configured. Google and Facebook sign-in are shown but not connected.

### Data licences and research

Place and boundary data keep their own licences. See [the place data notices](backend/data/places-20261222/README.md), [the boundary notice](backend/app/data/sri_lanka.NOTICE.txt) and [the accessibility records](backend/app/venue_evidence/README.md). The ranking studies are described in [research/ML.md](research/ML.md).

The Inter font uses the [SIL Open Font License 1.1](lib/assets/fonts/Inter-OFL.txt) and the Phosphor icons use the [MIT License](lib/assets/fonts/Phosphor-LICENSE.txt). The authors and licences of the bundled photos are listed in [trip_photos.dart](lib/theme/trip_photos.dart) and [city_photos.dart](lib/theme/city_photos.dart).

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
