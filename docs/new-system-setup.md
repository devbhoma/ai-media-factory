# Set up the studio on another computer

This guide brings AI Media Factory to a new Mac, including free local AI, accounts and YouTube.
Basic requirements and explanations are in the [README](../README.md).

## Choose your way

| You want | Follow |
|---|---|
| **The same studio as now:** shows, cast, voices, scripts, videos, schedule, results | **Part A** (move), then parts C to F |
| **An empty studio** for a new owner or a new channel | **Part B** (fresh), then parts C to F |
| **Another person on a studio that already runs** | only **Part D** |

Only Part A gives the same result as today. The cast, exact voices, stories and videos live in the database and in
`storage/`, not in the code, so a fresh install starts without them.

## What the new Mac needs

- Apple chip (M1 or newer), 16 GB memory, 50 GB free disk
- Google Chrome, and Docker Desktop or Colima, both installed and Docker **running**
- [Homebrew](https://brew.sh)
- For Part A: an external drive in **APFS** format with 25 GB free

---

## Part A: move the whole studio

### A1. On the old Mac: save everything

1. Finish or stop running renders. In **Settings → Autopilot**, switch Autopilot off.
2. In the project folder, write down the folder path and make a fresh backup:
   ```bash
   pwd            # write this down: it is the OLD path
   make backup    # prints the name of the backup file
   ```
3. Stop the API, the portal and any workers (Ctrl-C in their terminals). Work done after the backup is not moved.
4. Copy the project to the external drive (here called `MediaSSD`):
   ```bash
   rsync -a --exclude .venv --exclude node_modules --exclude .next --exclude __pycache__ \
     --exclude tools/vendor/mflux-venv --exclude storage/cache --exclude storage/work \
     --exclude storage/local-ai-test ./ /Volumes/MediaSSD/ai-media-factory/
   ```

The copy holds the code with all branches, `.env`, the database backup, the videos and the local AI models. Programs
that belong to one computer are left out and installed again.

> **Private:** the copy contains your passwords, API keys and YouTube sign-in. Do not upload it or give it to anyone.
> Erase it when the new Mac works.

Do not download the code from GitHub for this move unless the branch you use was pushed there first.

### A2. On the new Mac: install

```bash
cp -R /Volumes/MediaSSD/ai-media-factory ~/ai-media-factory
cd ~/ai-media-factory
make mac-setup
make local-ai
```

Keep the copied `.env` as it is. Its `ENCRYPTION_KEY` (and `AUTH_SECRET`) must stay the same, otherwise the saved
sign-ins and keys cannot be read. If `STORAGE_ROOT`, `STORAGE_VOLUME`, `MODELS_DIR`, `FFMPEG_BIN` or `FFPROBE_BIN`
hold a path of the old Mac, correct or empty them.

### A3. Restore the database

The database remembers full file paths, so the old path is replaced while restoring. Do this **before** any other
database command: the database must still be empty.

```bash
make up
sleep 15
OLD="/path/you/wrote/down"          # from step A1, without a slash at the end
NEW="$(pwd)"
FILE="$(ls -t storage/backups/media_factory_*.sql.gz | head -1)"
echo "$FILE"                        # must be the backup you just made
gunzip -c "$FILE" | sed "s#$OLD#$NEW#g" | \
  docker compose exec -T postgres psql -U media -d media_factory -v ON_ERROR_STOP=1 -q
(cd backend && ../.venv/bin/alembic upgrade head)
```

If your videos were on an external drive (`STORAGE_ROOT` was set), keep the same drive name and those paths stay valid.

### A4. Local pictures

The models were copied; only their Python environment is new:

```bash
python3.12 -m venv tools/vendor/mflux-venv
tools/vendor/mflux-venv/bin/pip install mflux==0.24.0
```

Now go on with [Part C](#part-c-start-and-check). Sign in with your old account and password.

### A5. Use one Mac only

After the move, do not run the old studio any more. Two copies could upload the same video twice. Videos already
scheduled on YouTube go out by themselves. Keep the old Mac's files until everything in Part F is checked.

---

## Part B: a fresh, empty studio

### B1. Install

```bash
git clone <repository url> ~/ai-media-factory
cd ~/ai-media-factory
git checkout <branch>      # the branch with the newest work, if it is not in main yet
make mac-setup
```

### B2. Settings

Open `.env` and set:

```bash
AUTH_SECRET=<output of: openssl rand -hex 32>
ENCRYPTION_KEY=<another output of: openssl rand -hex 32>
RUN_JOBS_INLINE=true
```

Use new secrets. Never copy another person's `.env`.

### B3. Database and first account

```bash
make up
sleep 15
(cd backend && ../.venv/bin/alembic upgrade head)
(cd backend && ../.venv/bin/python -m app.cli create-admin --email you@example.com --name "Your Name" --phone +910000000000)
```

The password needs at least 8 characters with letters and numbers. This account is the **administrator**.

### B4. Local AI

```bash
make local-ai                        # voices and word timings
make models                          # offline voice, 120 MB
make local-text                      # Ollama
make ollama                          # leave running; use a second terminal for the rest
```

```bash
make local-text MODEL=gemma4:12b     # 7.7 GB
python3.12 -m venv tools/vendor/mflux-venv
tools/vendor/mflux-venv/bin/pip install mflux==0.24.0
tools/vendor/mflux-venv/bin/mflux-save --model flux2-klein-4b --quantize 4 \
  --path tools/vendor/models/flux2-klein-4b-q4      # downloads about 16 GB, keeps 4.3 GB
```

---

## Part C: start and check

Three terminals in the project folder:

| Terminal | Command |
|---|---|
| 1 | `make ollama` |
| 2 | `caffeinate -i make backend` (also keeps the Mac awake) |
| 3 | `make frontend` |

Open http://localhost:3000 and sign in. http://localhost:8000/api/health must show `database: true` and `redis: true`.

### Settings for a new account

A moved studio (Part A) already has these. **Every new account needs them**, because it starts with text cards instead
of pictures, the Classic pipeline and cloud text models. Open **Settings → Channel**:

| Setting | Administrator | Invited person |
|---|---|---|
| Language | Hindi | Hindi |
| Narrator | Hindi neural narrator | Hindi neural narrator |
| Production pipeline | Enhanced | Enhanced |
| Image provider | This Mac only (free) | Gemini first, or OpenAI images |
| AI models, every task | This Mac only | leave on Cloud only |

Save. The administrator then presses **Test the local model**. In **Settings → Autopilot**, keep Autopilot and Auto-publish off until you
have approved some videos.

---

## Part D: accounts and new people

### Invite a person

1. The administrator opens **Settings → Account → People**, enters the email address and presses **Invite**.
2. Copy the link and send it yourself; the app sends no email. The link is shown once and works for 72 hours.
3. The person opens it and enters name, phone number with country code, and a password.
4. They land on their Account page, with their **own empty workspace and channel**.

### What a new person must know

- Every person has a separate studio. They cannot see your shows, and two people cannot work in the same studio yet.
- **Local text and picture models work only in the administrator's studio.** An invited person needs their own Gemini
  or OpenAI key, entered under **Settings → Account → Your AI keys**. The administrator's keys are not shared. The free
  voices work for everyone.
- Somebody who wants everything free and local needs their own installation (Part B), where they are the administrator.
- They connect their own YouTube channel (Part E).
- The app is set up for **one computer**. The invitation link starts with `localhost`, so it must be opened on the Mac
  that runs the studio. Use from other devices needs a server with its own web address and HTTPS, which this guide
  does not cover.

### First day for a new person

1. Accept the invitation and sign in
2. Enter a Gemini or OpenAI key, then make the settings from Part C
3. Connect YouTube (Part E)
4. **Shows → + New show:** name, video template, premise, audience, days and times
5. **Shows → Characters:** add the cast with look, age and voice
6. Open the show, press **Get 6 new ideas**, then **Make this video** on one of them
7. Read and approve the script, render, and watch the video in the **Inbox**
8. **Approve & schedule**

### Other account tasks

| Task | How |
|---|---|
| Change your password | Settings → Account → Change password (signs out other devices) |
| Block a person | Settings → Account → People → **Disable** |
| Administrator forgot the password | run the `create-admin` command again with the **same email** and a new password |

Do not run `create-admin` with another person's email: it makes them an administrator.

---

## Part E: YouTube

1. Set up a Google Cloud project as described in the [README](../README.md#connect-youtube). A moved studio keeps its
   project; nothing changes, because the address is still `localhost`.
2. Add every Google account that will connect as a **test user** on the OAuth consent screen.
3. Put `YOUTUBE_CLIENT_ID` and `YOUTUBE_CLIENT_SECRET` into `.env` and restart the API.
4. **Settings → Connect YouTube**, and choose the right YouTube channel. After a move, press **Reconnect YouTube** if the
   Inbox asks for it.
5. Renew the sign-in every 7 days while the Google app is in "Testing".

One workspace publishes to one YouTube channel. A second channel, such as a kids channel, needs its own account in the
studio.

---

## Part F: check that it is the same

| Check | Good result |
|---|---|
| **Shows** | all shows are there (Part A) |
| **Shows → Characters** | cast with their voices |
| Open an old unpublished video | it plays |
| **Publishing → Calendar** | booked videos with the right dates |
| Settings → Test the local model | answers with a Hindi line |
| Make one doodle Short | done in a few minutes, with voice and captions |
| Make one ब्लॉक वर्ल्ड Short | works (tests Chrome) |
| Make one Bhakti Short | works (tests local pictures; 15 to 40 minutes on a Mac mini M4) |
| `make test` | all tests pass |
| `make backup` | prints a new backup file |

Published videos may not play from the new Mac's disk: the studio removes local copies after their Google Drive
backup and shows the YouTube video instead.

---

## The shows today

Part A brings these with all details. For a fresh studio, this table helps to build similar shows by hand; looks and
voices must then be chosen again.

| Show | Video template | Time (IST) | Cast |
|---|---|---|---|
| बंटी का घर | Doodle sketch comedy | daily 19:00 | बंटी, मम्मी, पापा, दादाजी, बोटू |
| गेमिंग स्क्वाड | Toon explainer on 3D places | Tue, Thu, Sat 13:00 | राहुल, टिंकू, सोनू, पिंकी |
| भक्ति कथाएँ: रामायण | Anime style | Mon, Wed, Fri, Sun 13:00 | श्री राम, माता सीता, लक्ष्मण जी, हनुमान जी, जामवंत जी, सुषेण वैद्य |
| भक्ति कथाएँ: श्री कृष्ण लीला | Anime style | shares the time with रामायण | बाल कृष्ण, यशोदा मैया, नंद बाबा, बलराम, राधा रानी, मधुमंगल |
| ब्लॉक वर्ल्ड स्क्वाड | Block world adventure | paused | कबीर, मिष्टी, फुस्स, भुक्खड़, पत्थर सिंह, निंजा नानी, सेठ सिक्का, ममी बाबू, राजा खटपट |
| धिन चक जंगल बैंड | none; made from song sheets | paused | ढोलू हाथी, टिपटिप बंदर, झुनझुन खरगोश, भोंपू भालू, सुरीला मोर |

Children in any show get child voices. The long ब्लॉक वर्ल्ड stories and the jungle songs come from sheets in the code
and need a show with exactly the name above.

## Problems

| Problem | Fix |
|---|---|
| Restore stops with "already exists" | the database was not empty. On a **new Mac only**: `docker compose down -v`, then step A3 again. This deletes that Mac's studio database |
| Videos or pictures are missing after the move | `OLD` was not exactly the old folder path; empty the database as above and restore again |
| YouTube shows "not connected" and saved keys are gone after a move | the `.env` is not the one from the old Mac |
| "Local pictures are only available in the owner's workspace" | an invited person chose a local model; see Part D |
| Videos show only text cards | Settings → Image provider → This Mac only (free) |
| Local pictures "not installed" | repeat A4, or the picture steps in B4 |
| Google says "access blocked" | add the Google account as a test user |
| Invitation link does not open | open it on the Mac that runs the studio, within 72 hours |

More fixes are in the [README](../README.md#problems-and-fixes).
