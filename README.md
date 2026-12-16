# Foresight

**Predictive dispatch for dealership service departments.** Team Vortex's prototype for Tek-Qubit: Women of Impact 2026 (Tekion), use case *Autonomous Appointment & Dispatch Orchestrator*.

**Live prototype:** [foresight-ten-eta.vercel.app](https://foresight-ten-eta.vercel.app). Nothing to install: pick a demo account on the sign-in page. **Neha** is the service manager; start with her.

**GitHub repository:** [github.com/aryasd29/foresight](https://github.com/aryasd29/foresight), with the full commit history.

A service manager promises every customer a pickup time, then spends the day finding out which promises will break. Foresight finds out first. It learns from the workshop's own repair-order history, replays the rest of today 1,000 times to see which cars will miss their promised time, and proposes a better plan: moving a car to another bay, re-ordering a queue, pulling a part from the sister store. Nothing changes until a person approves it.

![Today, in night mode](docs/today.png)

### Run it in two minutes

1. With [Docker](https://www.docker.com/products/docker-desktop/), run `docker compose up --build` in this folder. Without Docker, you need Python 3.11+ and Node.js 18+: double-click `start.bat` (Windows) or run `./start.sh` (macOS, Linux). The first start installs everything and builds the web app, which takes a few minutes.
2. Open **http://localhost:8000** and pick a demo account. **Neha** is the service manager; start with her.
3. Follow [A five-minute demo](#a-five-minute-demo).

**The assistant's AI key.** The submission ZIP already has a key for the judges in `backend/.env`, so **Ask Foresight** works straight away. From GitHub, add your own free key (see [Switching on the language model](#switching-on-the-language-model)); without one, everything else works the same and the assistant answers common questions from built-in rules.

---

## Business impact

The same day, with the same two disruptions (a late brake-pad delivery and an urgent EV walk-in), simulated 1,000 times with Foresight and 1,000 times without it:

| | Without Foresight | With Foresight |
|---|---:|---:|
| Cars expected to miss their promised time | 3.1 | **0.7** |
| Bay-hours lost with a car on the lift waiting for a part | 7.1 | **1.6** |
| Customers surprised by a delay (no early message) | 3.1 | **0.1** |
| Chance every promise that day is kept | 0% | **36%** |

Reproduce it with `cd backend && python -m scripts.demo_day`. It replays the five-minute demo below through the API in a throwaway data folder, in about 15 seconds. The forecast is repeatable, because each simulated car draws from a fixed block of random numbers. The optimiser searches for a fixed 3 seconds, so it can settle on a slightly different plan from run to run, and the last row can move by a point or two (34% to 36% in our runs).

**What that could be worth (a modelled estimate, not a measurement).** The scenario recovers about 5.5 bay-hours. Assuming a more cautious **2 recovered bay-hours a day**, a labour rate of **$140 an hour** and **290 working days**, that is **2 × $140 × 290 = $81,200 a year** for one workshop, before counting the customers who stay because they were told early. The rate and the days are assumptions; change them for a real dealership.

---

## Who uses it

| Role | Signs in to | Can |
|---|---|---|
| **Service manager** | Today | Optimise the plan, apply fixes, move cars and undo those moves, move the workshop clock, report any problem, set up the day, approve the assistant's suggestions, answer technicians' reports, message a technician |
| **Technician** | My day | See their own bay and queue, and nothing about anyone else's; start and finish cars; report a job needing more time, extra work that needs the customer's OK, another part needed, a late or arrived part, having to leave early, or anything else as a message. Only for cars in their own bay |
| **Admin** | Dealership | Runs the whole dealership: sees every workshop at once, opens any of them, adds workshops, and decides who works in each. In the workshop they have open, everything a manager can, plus invite people, make password reset links, change roles and read the audit trail |
| **View only** | Today | See the whole workshop's day and run what-ifs; change nothing |

Roles are enforced on the server for every request. The interface hides what a role can't do, but hiding a button is never the only protection: a technician's screen is only ever sent the cars, customers and forecast for their own bay, so other bays, colleagues' speeds, Insights and the activity log never leave the server. The same goes for what the assistant can look up for them. If a car moves to another bay, the technician who had it is told where it went. Each workshop has its own day, so a manager at Whitefield never sees or changes Bengaluru North. Only an admin covers more than one workshop, and only their own dealership's.

### Notifications and live updates

Every open screen stays current without reloading, so a change made on one phone shows on every other screen within a second or two. Running on one computer, the server keeps a live connection to each browser (server-sent events). Hosted on Vercel, where no server stays running between requests, each saved change sends a short "changed" message through Supabase Realtime to every screen of that workshop. The message says only that something changed, never what, and goes to a channel whose name only signed-in people of that workshop are given. The bell at the top right lists what other people did that affects you. A pop-up shows each new one, and, if you allow it, your browser shows them too while Foresight is in another tab.

| Who | Is told when |
|---|---|
| Service managers and admins | A technician reports anything: more time, another part (with a reminder to check it's ordered), a late or arrived part, starting or finishing a car, having to leave early, or a message. Also when a car becomes likely to be late and Foresight texts the customer |
| A technician | Someone else changes their bay: a car moved in or out, a new walk-in, a different next car, a part arriving, their shift changing, a message from the manager, or the answer to their report |

Some notifications ask the manager to act. **I found extra work** changes nothing until the manager asks the customer and presses **Customer said yes** (the time is added and the day re-planned) or **Customer said no**. Messages and part requests have **Mark as dealt with**. Either way the technician is told the answer. Nobody is notified about their own change, but a technician is told when Foresight re-plans their bay because of their report.

Edge cases handled: two managers answering the same report (the second is told who already dealt with it); a report on a car that has just been moved to another bay (the technician is told whose bay it is in now); a screen that was out of date when someone acted (it reloads the day after the refusal); a dropped connection (the bell shows "Reconnecting…" and the browser reconnects by itself); a removed account or a password change elsewhere (the screen goes back to sign-in); a role change (the screen reloads with the new role); a technician removed from the roster (their account is unlinked rather than left pointing at nobody); a part found mid-job (the car waits on the lift, then needs about a quarter of its time to finish); a part of the screen that fails to draw (see below).

### If part of the screen fails

An error while drawing one part of the screen never blanks the whole app. React error boundaries (`frontend/src/components/ui/ErrorBoundary.tsx`) catch it at three levels:

| Where it fails | What the person sees |
|---|---|
| A page (Today, Cars, Workshop…) | The navigation bars stay. The page says it couldn't be shown and offers **Try again**, **Back to Today** and **Reload the page**. Going to another page clears the error. |
| A drawer or dialog (a car, the assistant, Optimise…) | The panel is replaced by a short message with **Close**; the page behind it keeps working. |
| Anything else | A full-screen message with **Reload Foresight**. |

Nothing on the server is changed by any of these: every change is saved before the screen draws it. Each error is written to the browser console with where it happened, starting `[Foresight]`.

### Where everything is kept

On your own computer everything is kept in one SQLite database, `backend/data/foresight.db` (or `FORESIGHT_DATA_DIR`). SQLite is built into Python, so there is nothing extra to install or run. Back up that one file and you have everything. Hosted, the same tables live in Postgres (Supabase's free database) when `DATABASE_URL` is set, so any number of server copies can share them. The queries are the same for both; `backend/app/db.py` translates the few differences.

| Table | Holds |
|---|---|
| `stores` | Each workshop, the dealership it belongs to, and when it was closed (if it was) |
| `users` | Accounts (emails are unique, whatever their case; passwords only as hashes) |
| `links` | Invite and reset links (only as hashes), kept after use as a record |
| `days` | Each workshop's current day: bays, cars, plan, and a number that goes up with every save |
| `activity` | Every update to every day, with who made it and the cars it touched |
| `notices` | Every notification and how it was answered |
| `audit` | Sign-ins, refused requests and account changes |
| `ended_sessions` | Sign-ins that were signed out (or replaced by a new sign-in) before they expired, so they stay ended after a restart |
| `sign_in_failures` | Recent wrong passwords, new workshops and assistant questions, counted for the limits below (kept for a day) |
| `conversations`, `pending_actions` | The assistant's conversations and the **Apply** buttons it offered |

Each change is saved in one transaction: the day, its new activity rows and its notifications are written together, or not at all. If a change fails halfway, the server reads the day again, so it never keeps half a change in memory. On Postgres the whole change is one transaction that starts by locking that workshop's row: when two people act at the same moment through different server copies, the second waits a moment and builds on the first, and nothing is lost. Every request checks that number in `days` and reads the day again if another copy has saved a newer one. Loading a new day keeps the old day's activity and notifications in the database. Earlier versions kept JSON files in the data folder; on its first start Foresight copies them into the database once and leaves the files as they were.

### Accounts

- **Signing in:** the sign-in page has two sides, **Staff** and **Admin**. Both take an email and password; only the Admin side offers the demo admin and setting up a new dealership.
- **New dealership:** whoever runs one sets it up from the sign-in page (**Admin** → **Set it up**), with its first workshop, and becomes its admin (turn this off with `FORESIGHT_SIGNUP=0`). The workshop starts with its own copy of the sample day, the same made-up cars, technicians and 8:00 AM start as the demo accounts, so there is something to try. Today says so in a banner, **You're looking at a sample day**, with buttons to load your own day in Setup and invite your team, until the workshop loads its own day or the banner is hidden. The demo workshops don't show it.
- **The admin is the dealership.** A dealership has one or more workshops, and its admins run all of them. **Dealership** shows every workshop side by side (cars, cars at risk, who manages it) and adds another; the workshop's name at the top of every page switches between them. Managers, technicians and viewers work in one workshop and never see the others.
- **Which workshop is open belongs to the screen, not the account.** Two laptops, or two tabs, signed in as the same admin can show different workshops. Every request names the workshop on that screen, so a change always lands in the one being looked at, and the server checks each time that it belongs to the admin's dealership.
- **Dealerships are private.** One dealership's workshops, people, cars and audit trails are never seen by another: Vikram, the demo admin, runs Bengaluru North and Whitefield but can't see who signed up elsewhere, and those dealerships can't see the demo one. The sign-up form says so.
- **Who can sign in:** **People** lists everyone in the open workshop, one line each, with whether they can sign in. Technicians in the day's plan who have no account yet are listed too, with an **Invite** button.
- **Who works where:** in **People** → **Change**, an admin can give someone another role or bay, or move them to another of the dealership's workshops, where a technician gets a new bay.
- **Closing a workshop:** once nobody works there, an admin can close it on the **Dealership** page. It leaves the list and its invites stop working; its records stay in the database. The demo workshops, and a dealership's only workshop, can't be closed.
- **Renaming a workshop:** an admin can rename any of their workshops on the **Dealership** page (for a typo, say). The name must differ from every other workshop's, the change goes in the audit trail, and other open screens show it next time they're brought to the front. The two demo workshops keep their names, because the walkthrough relies on them.
- **Inviting people:** in **People** → **Invite someone**, or next to a technician's name, an admin makes a one-time invite link to the open workshop for a role (and, for a technician, their bay), optionally for one email address. The person opens it, chooses their name and password, and is signed in. Links expire after 7 days and can be cancelled.
- **Forgotten passwords:** an admin makes a one-time reset link (24 hours). Using it signs that person out everywhere else.
- **Change password:** from the account menu. Other devices are signed out; this one carries on.
- **One person per browser:** as on any website, every tab of a browser shares one sign-in. Signing out in one tab signs out all of them at once; signing in as someone else ends the previous session, and any other open tab says so and moves to the new account instead of carrying on as the old one. To show two people side by side on one computer, use a normal window and a private window, or two devices.
- **Safety:** passwords are hashed (PBKDF2), links are stored only as hashes, five wrong passwords pause sign-in for that email for 10 minutes, one visitor can create at most 5 workshops an hour and ask the assistant at most 30 questions in 10 minutes (`FORESIGHT_SIGNUPS_PER_HOUR`, `FORESIGHT_QUESTIONS_PER_10_MIN`), sign-ins survive a server restart, and signing out ends that session for good.

---

## How it works

```mermaid
flowchart LR
    subgraph Inputs
      H[(Repair-order history<br/>3,000 jobs · 1,200 deliveries · 2,600 appointments)]
      B[Today's bookings<br/>and technicians]
      E[Live events<br/>late part · walk-in · overrun · no-show]
    end
    H --> L[Learner<br/>speed per technician and job,<br/>supplier lateness, no-shows]
    B --> S
    E --> S
    L --> F
    S[Lane state<br/>one per store] --> F[Monte Carlo forecast<br/>1,000 simulated days]
    F --> R[Recommendations<br/>each tested in simulation]
    F --> O[Optimiser<br/>OR-Tools CP-SAT + local search]
    R --> P{Service manager<br/>approves}
    O --> P
    P --> S
    S --> UI[Web app<br/>Today · Cars · Workshop 3D · My day]
    S --> A[Assistant<br/>open model + 16 tools]
    A -- proposes, never applies --> P
```

1. **Learn.** From history Foresight learns distributions, not averages: how long each technician really takes on each kind of job compared with book time, how late each supplier delivers, and how often customers don't show up at each hour.
2. **Forecast.** It simulates the rest of the day 1,000 times, drawing job durations, part arrivals and no-shows from those distributions. If the Creta misses its pickup in 600 of 1,000 runs, its risk is 60%.
3. **Recommend.** It tries every useful move, re-order and sister-store transfer against the same simulated days and suggests the ones that remove the most risk.
4. **Optimise.** On request, Google OR-Tools CP-SAT rebuilds the whole plan (EV certification, shift ends, arrival and part-ready times, weighted lateness). The new plan is kept only if the simulation agrees it is better, then refined move by move. The manager sees before-and-after numbers first.
5. **Override, with a way back.** A manager can move any car by hand. Foresight keeps its last plan, so **Undo my moves** puts every car that hasn't started back where Foresight had it. Once Foresight re-plans, that new plan is the one to go back to.
6. **React.** When something happens, the forecast updates at once; with *Fix problems automatically* on, Foresight re-plans and texts any customer whose car is now likely to be late.
7. **Explain.** Every decision is logged with its reason and the person or agent who made it.

![The workshop page: the live plan in 3D. Cars drive to their new bays when the plan changes.](docs/workshop.png)

### The assistant

The assistant is an open-source language model (OpenAI's open-weight gpt-oss-120b on Groq, or any model you run with Ollama) connected to Foresight through 16 tools:

| Kind | Tools | Changes anything? |
|---|---|---|
| Read | lane overview, find a car, explain a car, recommendations, bay status, learned patterns, activity log and, for an admin, the dealership's workshops side by side | No |
| Simulate | what if a technician leaves, what if I move a car, what if a part is late, preview a better plan | No: run on a copy of the day |
| Propose | propose the better plan, propose a recommendation, propose a move, undo moves made by hand | No: puts an **Apply** card in the chat |

Every number in an answer comes from a tool call, so the model can't invent a forecast. An admin can ask about every workshop of the dealership; each number says which workshop it is from, and questions about one car or a change need that workshop open. Everyone else is told it can see only the workshop they work in. Only a service manager or admin can press **Apply**, the proposal expires after 15 minutes, and both the proposal and the approval go in the audit trail. Conversations remember context ("and what about the City?"). Each role only gets the tools it is allowed to use: a technician gets the lane overview, find, explain and bay status tools, and those answer only about their own bay.

If no model is configured or the model can't be reached, the assistant says so plainly and answers common questions from built-in rules, labelled as such. It never pretends.

---

## Run it

### With Docker (recommended)

```bash
cp backend/.env.example backend/.env     # optional: add your Groq key, see below
docker compose up --build
```

Open **http://localhost:8000** and pick a demo account. Saved days, accounts and the audit trail live in the `foresight-data` volume.

### Without Docker

You need Python 3.11+ and Node.js 18+. Then run `./start.sh` (macOS, Linux) or double-click `start.bat` (Windows). The first run creates the Python environment, installs everything and builds the web app; after that it starts in seconds.

### Host it free on Vercel and Supabase

This gives you a public https address that works on any laptop or phone. Both free plans need no card.

1. **Database.** At [supabase.com](https://supabase.com), create a project in **West EU (London), `eu-west-2`**, the same place the API runs (see step 3). Choose a database password of letters and digits only, and keep it.
2. Note three things from the project:
   - **Connect** (top of the page), then **Transaction pooler**: the connection string, port 6543. Put your password in place of `[YOUR-PASSWORD]`. This is `DATABASE_URL`.
   - **Project Settings**, then **Data API**: the project URL, `https://<id>.supabase.co`. This is `SUPABASE_URL`.
   - **Project Settings**, then **API Keys**: the publishable (or `anon`) key. This is `SUPABASE_ANON_KEY`. It is meant to be public; it only lets browsers listen for "changed" messages. The secret key is optional (`SUPABASE_SECRET_KEY`); without it the server sends with the publishable key.
3. **Website.** At [vercel.com](https://vercel.com), sign in with GitHub and import this repository. Vercel reads `vercel.json`: it builds the web app and runs the API from `api/index.py`. The API runs in London (`"regions": ["lhr1"]` in `vercel.json`), next to the Supabase project in `eu-west-2`. Keep the two together: one click can take several database steps, and each one crosses the distance between them. Our deployment uses London for both. A Supabase project can't change region after it is created, so if yours is elsewhere, change `regions` instead:

   | Supabase region | Vercel `regions` |
   |---|---|
   | West EU (London), `eu-west-2` | `lhr1` |
   | Central EU (Frankfurt), `eu-central-1` | `fra1` |
   | South Asia (Mumbai), `ap-south-1` | `bom1` |
   | Southeast Asia (Singapore), `ap-southeast-1` | `sin1` |
   | East US (N. Virginia), `us-east-1` | `iad1` |

   The pooler address in `DATABASE_URL` (`aws-0-<region>.pooler.supabase.com`) shows which region a project is in. Before deploying, open **Environment Variables** and add `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_ANON_KEY` and, for the assistant, `FORESIGHT_AI_API_KEY`. Add `FORESIGHT_ADMIN_PASSWORD` too, a password you choose for the demo admin: without it, anyone who finds the address can open the admin with one click. Optional: `FORESIGHT_DEMO_PASSWORD`.
4. Deploy. The first request creates the tables and the demo accounts. Open the address on two laptops, sign in as two people, and watch one person's change appear on the other's screen.

Notes: Vercel's free plan is for personal, non-commercial projects. Supabase pauses a free project that goes unused for a week; Vercel calls `/api/keep-awake` once a day (`crons` in `vercel.json`) so that doesn't happen. If it ever does, open the Supabase dashboard and press **Restore**. Live updates without Supabase still work: leave out the two `SUPABASE_` settings and screens check every four seconds instead. `FORESIGHT_LIVE` (`sse`, `supabase` or `poll`) picks the method by hand. On Vercel, session cookies are sent only over https by default.

### Switching on the language model

Get a free API key at [console.groq.com](https://console.groq.com) and put it in `backend/.env`:

```
FORESIGHT_AI_PRESET=groq
FORESIGHT_AI_API_KEY=gsk_...
```

Keep the key in that file only. It is listed in `.gitignore` and `.dockerignore`, so it is never committed, copied into the image or zipped.

To keep everything on your own machine instead, install [Ollama](https://ollama.com), run `ollama pull qwen2.5:7b-instruct`, and set `FORESIGHT_AI_PRESET=ollama`. With Docker, use `docker compose --profile local-ai up --build` and set `FORESIGHT_AI_BASE_URL=http://ollama:11434/v1`. Any other OpenAI-compatible endpoint works with `FORESIGHT_AI_BASE_URL` and `FORESIGHT_AI_MODEL`. Hosted models get retired (Groq shut down Llama 3.3 70B in August 2026), so if the chat reports a 404, pick a current model from console.groq.com/docs/models and set `FORESIGHT_AI_MODEL`.

Groq's free tier allows a few thousand tokens a minute per model. To stay inside it, Foresight sends only the conversation text between questions (numbers are re-checked with tools each time), asks gpt-oss to keep its reasoning short, and when the limit is hit it waits a few seconds and then answers with the smaller `openai/gpt-oss-20b`. If both are busy, the chat says so and gives a built-in answer.

**One answer has 40 seconds.** Hosted on Vercel, a request is stopped after 60 seconds (`maxDuration` in `vercel.json`), and one answer can take several model calls and tools. So every model call, rate-limit wait and tool of an answer shares a 40-second budget (`FORESIGHT_AI_TURN_BUDGET`). Each model call is given only the time that is left, a rate-limit wait is skipped when there isn't time to ask again afterwards, and no new tool starts once the budget is used up. When it runs out, the chat says so and gives the built-in answer, along with any **Apply** cards already proposed, instead of the request being cut off with no answer. The 20 seconds left over cover a tool that is already running (a plan preview takes a few seconds) and a fresh server copy starting. If the hosting still stops a request, the screen says it took too long rather than showing a bare error code.

### Demo accounts

| Name | Role | Workshop |
|---|---|---|
| Neha Rao | Service manager | Bengaluru North |
| Meena | Technician (Bay 2) | Bengaluru North |
| Vikram S | Admin | The whole dealership: Bengaluru North and Whitefield |
| Sana M | View only | Bengaluru North |
| Joel D | Service manager | Whitefield |

The sign-in page has one-click buttons for these while `FORESIGHT_DEMO_LOGIN=1`. They only ever open these five accounts, never someone who signed up or was invited. They also have a password, `FORESIGHT_DEMO_PASSWORD` (a random one is printed in the server log if you leave it empty). With `FORESIGHT_ADMIN_PASSWORD` set, Vikram has no one-click sign-in: choose **Admin** and type that password. Change the setting and restart to change it. For a real deployment set `FORESIGHT_DEMO_LOGIN=0`, a long `FORESIGHT_SECRET_KEY`, and `FORESIGHT_COOKIE_SECURE=1` behind HTTPS.

### Try your own day

`demo/` has a ready-made day to upload: 18 bookings (`bookings-demo.csv`) and six technicians (`technicians-demo.csv`), including a second EV-certified technician on a late shift. In **Setup** → **Upload a spreadsheet**, choose both files and press **Upload and forecast**. One booking (the Honda City) has no technician, so Foresight picks one. Without the technicians file, the bookings are shared among the usual five technicians.

---

## A five-minute demo

Start from the sample day: **Setup** → **Load sample day**. It resets the workshop clock to 8:00 AM and turns **Fix problems automatically** back on.

1. Sign in as **Neha**. Today shows 3 of 14 cars at risk. Select the **Creta**: its technician is slow on brake jobs and its supplier is often late.
2. Press **Optimise today's plan**. The preview shows what would change (including backup pads for the Creta from the sister store) and the before and after numbers. Press **Apply this plan**.
3. Open any car and use **Move to another bay** to overrule the plan. The dials show what it costs; **Undo my moves**, under the dials, puts the car back where Foresight had it.
4. Press **+1 hr** next to **Workshop time**, at the top of the page.
5. **Report a problem** → *A part is late* → Creta, 12:30 PM.
6. **Report a problem** → *A car walked in*: Ioniq 5, EV diagnostics, promised 12:30 PM, urgent. Only Ravi works on EVs; watch the plan adjust and the cars drive to new places on **Workshop**.
7. Open the **Assistant**: "What if Arjun leaves at 2 PM?", then "Find a better plan" and press **Apply**.
8. Press **Compare with no re-planning** on Today to see the difference Foresight made.
9. Sign out and sign in as **Meena** to see a technician's day, then, under **Admin**, as **Vikram** to see both workshops side by side on **Dealership**, open Whitefield, and choose who works there in **People**.

---

## Tests

```bash
cd backend && python -m pytest -q
```

169 tests, about a minute and a half, no network and no paid APIs (the language model is replaced by a scripted fake). The database tests run on SQLite and, when `pgserver` is installed (`pip install pgserver`, a throwaway Postgres), on Postgres too; `FORESIGHT_TEST_POSTGRES=1 python -m pytest -q` runs the whole suite with the app on Postgres, as it runs when hosted. They check that:

- learning recovers the behaviour hidden in the synthetic history, and forecasts are repeatable;
- a sister-store transfer lowers the Creta's risk, and EV work stays with EV-certified technicians;
- the database saves a day and opens it again, keeps every update from earlier days, saves each change all or nothing (and drops a failed change from memory), lets two server copies take turns changing one day without losing either change, and moves the old JSON files in once;
- a full day of disruptions runs through the API, CSV uploads are validated, a saved day survives a restart, and cars moved by hand can be put back exactly where Foresight planned them;
- technicians' reports reach managers and not themselves or another store, managers' changes reach the technician whose bay they touch, extra work waits for the customer's OK, a car can be started and finished, a part found mid-job keeps the car on the lift, and notifications survive a restart;
- a new workshop is separate from the others, says when it is showing the sample day, and can be renamed only by its admin (never to another workshop's name, and never a demo workshop), invite links work once (and only for their email), reset links and password changes sign out other sessions, five wrong passwords pause sign-in, a browser is signed in as one person at a time, signing out lasts through a restart, and demo sign-in opens only the demo accounts, and never the demo admin once it has a password;
- an admin sees and opens every workshop of their dealership and nothing of any other, a change lands in the workshop on that screen, nobody else leaves their own workshop whatever a request says, workshops can be added, staffed and closed (and a closed one's id and records are never reused), people can be moved between them, a database from before dealerships is grouped without joining any two that were separate, and the assistant never gives one workshop's numbers as another's;
- every endpoint needs sign-in, passwords are hashed, tampered or foreign session tokens are refused, a viewer can't change anything, a technician can only report on their own bay, nothing a technician receives (screens, car details, refusals, the assistant with or without a model) mentions another bay's cars, customers or technicians, stores can't see each other, admins manage accounts, refusals are audited, and the optimiser preview changes nothing;
- live updates pick the right method from the settings, a saved change sends Supabase only that something changed, on a channel per workshop that can't be guessed, and Supabase being down never stops a change;
- the assistant uses live data, keeps context across turns, never changes the plan during a what-if, handles unknown cars, bad arguments, runaway tool loops and rate limits, keeps every answer inside its time budget (each model call capped to the time left, no wait or new tool once it is used up), falls back honestly without a model, gives each role only its tools, and that **Apply** works only for a manager in the same store, only once, and refuses a suggestion that is no longer valid; its conversations and **Apply** buttons work whichever server copy receives the request;
- impossible times, unusable characters and broken files are refused with a clear message, and can never stop a day from opening;
- one visitor can't create workshop after workshop or use up the assistant, and the sample day puts everything back as it first was.

The web app is type-checked by `npm run build` (`tsc -b` runs first).

---

## Project layout

```
Dockerfile, docker-compose.yml   one image: builds the web app, serves it and the API on :8000
vercel.json, api/index.py        hosting on Vercel: the web app from frontend/dist, the API as a Python function
requirements.txt                 what the hosted API needs (backend/requirements.txt is for your own computer)
backend/
  app/engine/          history and learning, vectorised Monte Carlo, OR-Tools optimiser
  app/lane.py          one store's day: state, agents, events, explanations, baseline comparison
  app/auth.py          accounts, password hashing, signed sessions, roles and permissions
  app/db.py            the database (SQLite, or Postgres when DATABASE_URL is set): tables, all-or-nothing saves, moving old JSON files in
  app/live.py          how open screens hear about changes: server-sent events, Supabase Realtime or checking every few seconds
  app/stores.py        one lane per store (multi-tenancy)
  app/audit.py         append-only audit trail
  app/assistant/       provider (Groq, Ollama, any OpenAI-compatible), tools, Apply cards, rules fallback
  app/main.py          FastAPI routes; serves the built web app
  scripts/             generate_history.py (synthetic data), demo_day.py (the business-impact numbers), make_submission.py (the submission ZIP)
  data/sample/         sample technicians, bookings and history
  .env.example         every setting, with notes
frontend/src/
  state/               AuthContext (who is signed in), LaneContext (the day, actions, chat, panels), live.ts (listening for changes)
  features/            auth, today, cars, job, report, optimise, assistant, workshop (three.js), myday, dealership, people, insights, setup
  components/          top bars, search, badges, drawers and dialogs, error boundaries
  styles/              tokens.css (colours, type, spacing), shell.css (top bars and page frame), cockpit.css (sign-in, assistant and page styles)
```

## API

Interactive documentation is at http://localhost:8000/docs. The main routes:

| Method | Path | Who | Does |
|---|---|---|---|
| POST | `/api/auth/login`, `/api/auth/logout`; GET `/api/auth/me` | anyone | Sign in and out |
| POST | `/api/auth/signup`, `/api/auth/join`, `/api/auth/reset`; GET `/api/auth/link/{code}` | anyone | Set up a dealership and its first workshop, join with an invite, set a password with a reset link |
| POST | `/api/auth/password` | signed in | Change your own password |
| GET | `/api/keep-awake` | anyone | Vercel's daily call, which stops Supabase pausing the free project |
| GET | `/api/live`, `/api/pulse`; `/api/stream` | all roles | How this screen hears about changes, what changed, and the live connection used on one server |
| GET | `/api/notifications`; POST `/api/notifications/read` | all roles | Your notifications, and marking them read |
| POST | `/api/notifications/{id}/handle` | manager, admin | Answer a report: customer said yes or no, or dealt with |
| GET | `/api/state`, `/api/jobs/{id}/explain` | all roles; a technician gets only their own bay | Everything the screens show for your store, and why one car is at risk |
| GET | `/api/learned`, `/api/compare` | manager, admin, viewer | What Foresight learned, and the day with and without re-planning |
| GET | `/api/replan/preview` | manager, admin, viewer | What the optimiser would change, without changing it |
| POST | `/api/replan`, `/api/recommendations/{i}/apply`, `/api/moves`, `/api/plan/undo-moves` | manager, admin | Change the plan, or undo moves made by hand |
| POST | `/api/events` | manager, admin; technician for own bay | Report a disruption, start or finish a car, or send a message |
| POST | `/api/whatif` | manager, admin, viewer | Simulate a technician leaving early |
| POST | `/api/chat`; `/api/assistant/actions/{id}/confirm` or `/reject` | all roles; confirm needs manager or admin | The assistant, and acting on its proposals |
| GET, POST; DELETE | `/api/workshops`; `/api/workshops/{id}` | admin | Every workshop of the dealership at a glance; add one; close one nobody works in. On any other route, the `X-Workshop` header (or `?workshop=`) says which of them an admin's screen has open |
| GET, POST, PATCH, DELETE | `/api/users` ; GET `/api/audit` | admin | Accounts and the audit trail |
| PATCH | `/api/store` | admin | Rename the open workshop (not the demo workshops) |
| GET, POST, DELETE | `/api/invites`; POST `/api/users/{id}/reset-link` | admin | Invite links and password reset links |

## Limits and next steps

- **The data is synthetic.** Pointing the learner at a real DMS export with the same columns is the step to production; inside Tekion ARC the inputs would arrive as live events instead of CSVs.
- **One bay per technician.** Shared lifts and jobs split between technicians would need shared-resource constraints.
- **Notifications stay inside Foresight.** They reach anyone with Foresight open (and the browser's own alerts), not email or SMS. Invite and reset links are copied and sent by the admin, because the prototype has no email service.
- **The workshop clock is simulated.** Technicians' Start and Finished buttons move cars on, but the clock itself still moves with **+15 min** and **+1 hr**; following the real time of day is the next step.
- **The free hosting sleeps.** After a quiet spell, Vercel starts a fresh server copy on the next click, which adds a second or two.
- **Each change waits for the one before it.** Changes to one workshop's day are made one at a time, which is right for a service lane; a group of hundreds of stores would split the day into smaller pieces.
- **One admin role.** An admin handles everyone's sign-ins in every workshop. A dealership can have several admins; letting service managers invite their own technicians would be the next step.
- **Customer messages are simulated.** They appear in the activity log; sending real SMS needs a messaging provider.
- **The assistant is only as good as its model.** gpt-oss-120b on Groq handles the tools well; small local models answer more slowly and occasionally pick the wrong tool, which the tool validation catches.
- **Font licence.** The FORESIGHT wordmark uses the free demo of Molgan, which is for personal use only; see `frontend/public/fonts/README.txt`. Everything else uses open-licence fonts.
