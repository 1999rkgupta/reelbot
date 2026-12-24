# reelbot

Makes original animated reels and posts them to Instagram and YouTube Shorts by itself, on free tools only.

It posts 20 reels a day, rotating through 7 types: `epic`, `trending`, `story`, `ai`, `frontend`, `backend`, `devops`. Four runs a day (about 06:17, 10:47, 15:17 and 19:47 IST) each make 5 reels and space them about 54 minutes apart in Buffer.

Each reel: pick an unused topic, read its Wikipedia article, write the script (Gemini), narrate it (Kokoro), animate, add music and captions, schedule.

## Setup

1. **Instagram**: create the account in the app, then switch it to a professional (Creator) account.
2. **GitHub**: create a **public** repository and upload this folder, including the hidden `.github` folder. Public repositories get free run time.
3. **Gemini key** (scripts): create a free key at https://aistudio.google.com/apikey
4. **Cloudflare key** (optional AI-painted epic scenes): create a free account, then an API token with Workers AI permission. Without it, or when the daily free limit is used up, the built-in drawings are used.
5. **Buffer** (posting): sign up free at https://buffer.com and connect two channels:
   - Instagram: choose the *Professional* option and sign in with Instagram. No Facebook account is needed.
   - YouTube: sign in with the Google account that owns the channel.

   Then create a key under *Settings > API* with access to read the account and channels, create and read posts, and upload assets. Never put a password anywhere in this project.
6. In the repository, open *Settings > Secrets and variables > Actions* and add these **secrets**:

   | Secret | Needed for |
   |---|---|
   | `GEMINI_API_KEY` | new scripts every day (without it, only the 3 starter scripts work) |
   | `BUFFER_API_KEY` | posting to Instagram and YouTube |
   | `PEXELS_API_KEY` | real photos that match the words. Free key at https://www.pexels.com/api/ (without it, reels use diagrams and public-domain pictures from Wikipedia) |
   | `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` | optional: AI-painted scenes for the epic series instead of the built-in drawings. Free for about 8 epic reels a day |

7. Put your handle in `config.toml`.
8. **Test**: *Actions > Daily reels > Run workflow*, leave *Post it* off. Download the reel from the run page. Then run once with *Post it* on.
9. **Nothing else to do**: once the keys are in, scheduled runs post by themselves every day. To pause, add a **variable** (next to Secrets) `AUTO_PUBLISH` = `false`.

If one platform fails, the other still posts. If Buffer says a channel needs refreshing, reconnect it there.

**YouTube limit:** Buffer's free plan allows 1 Short per 24 hours, so one complete `story` reel a day goes to YouTube and all reels go to Instagram. Epic episodes stay off YouTube because at 1 a day it would miss parts. To send a different reel, change which slot has `youtube = true` in `config.toml`. On a paid Buffer plan, set it for every slot and set `hours_between_posts = 0`.

## Changing things

- **How many reels:** `reels_per_run` in `config.toml`. 4 runs a day, so 5 = 20 a day, 2 = 8, 1 = 4. More than 5 does not fit Buffer's free queue of 10 waiting posts.
- **Epic series:** `epic` tells one story part by part, then starts the next name in `series` in `config.toml`. Add names, or reorder them, any time. Progress is kept in `data/history.json`. To go back to single stories, delete the `series` line.
- **Pictures:** `images` in each block. `diagram` = diagrams and code that show what is being said, with photos for everyday comparisons. `photo` = real photos, checked against each line, with diagrams where none fits. `art` = drawn scenes.
- **Types:** each `[slots.name]` block in `config.toml` is one type. Delete a block to stop it. For a new one, copy a block and add its name to `options` in `reels.yml`.
- Language: `auto` in `config.toml` uses Hindi for Indian topics and English for the rest. Set `"hi"` or `"en"` to force one.
- Voices and topics: `config.toml`.
- Descriptions are written in both Hindi and English, with the reel's own language first.
- Hashtags: 5 per reel (Instagram's limit): 3 about the topic, led by a trending search when it truly matches, plus 2 `popular_tags` from `config.toml`.
- Run times: `.github/workflows/reels.yml`, in UTC. Keep them 4.5 hours apart, or change `RUN_WINDOW` in `main.py` too.
- `data/history.json` lists every reel with its link, or the reason it failed. GitHub emails you if a run has a problem. To stop posting, set `AUTO_PUBLISH` to `false`.

## Run on your own computer

Needs Python 3.13, ffmpeg and cairo. Put the two Kokoro files named in `reels.yml` in `models/`, then:

    pip install -r requirements.txt
    python main.py epic

Tests: `pip install pytest && python -m pytest`

## Licences

Fonts: Mukta, Rozha One and JetBrains Mono (SIL Open Font License), icons: Material Design Icons (Apache-2.0), all in `fonts/`. Photos: Pexels licence, or public domain from Wikimedia. Voice: Kokoro (Apache-2.0). Music and built-in artwork are generated by this code.
