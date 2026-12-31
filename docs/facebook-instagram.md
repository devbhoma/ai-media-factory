# Facebook and Instagram: set-up

The app posts a finished video as a Reel to your Facebook Page and to the Instagram account linked to it. You can start a
post yourself on the video's page, or let all videos go out by themselves (see "Posting by itself").

Names and places of buttons in the Meta dashboard change often. If a step looks different, look for the word in **bold**.

## 1. The accounts

1. A **Facebook Page** for the channel (not a personal profile). You must be able to publish on it.
2. An **Instagram professional account** (Business or Creator). In the Instagram app: Settings → Account type and tools.
3. Link the two: on the Page, Settings → **Linked accounts** → Instagram.

## 2. The Meta app

1. Open <https://developers.facebook.com/apps> with the Facebook account that manages the Page, and press **Create app**.
2. Choose the type **Business** (if you are asked for a use case first: **Other**, then **Business**).
3. Add the products **Facebook Login for Business** and **Instagram** (API set-up *with Facebook login*).
4. In Facebook Login for Business → **Settings**, add this under **Valid OAuth Redirect URIs**, exactly:
   `http://localhost:8000/api/meta/oauth/callback`
5. In Facebook Login for Business → **Configurations**, create one with a **User access token** and these permissions:
   `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `instagram_basic`, `instagram_content_publish`,
   `business_management`. Copy its **configuration ID**.
6. In App settings → **Basic**, copy the **App ID** and the **App secret**.

You post only to your own Page, so Meta's App Review should not be needed. Keep your own account as administrator of the app.

## 3. The .env file

```bash
META_APP_ID=
META_APP_SECRET=
META_CONFIG_ID=
```

`META_CONFIG_ID` is the configuration ID from step 5. Without one, leave it empty: the portal then asks Meta for the
permissions itself. Do not write a comment on these lines, it would be read as the value.

Restart the API. Never send the App secret to anybody and never put it on GitHub.

## 4. Connect and test

1. Portal → **Settings** → **Connect Facebook and Instagram**. Choose the Page and the Instagram account, and allow everything.
2. With several Pages, the portal asks which one belongs to the channel.
3. Open one finished video and post it to **Facebook** first, then to **Instagram**.
4. While the Meta app is in **Development** mode, only people with a role in the app can see the posts. Switch it to
   **Live** (or **Publish → Go live**) when the test looks right. Meta says posts from the test time become visible then too.

If Meta refuses the `http://localhost` address, the connection cannot work from this Mac without an https address. Meta's
documentation does not say clearly whether localhost is accepted.

## Posting by itself

Settings → Facebook and Instagram → **Post all videos by themselves**. The aim: the same videos on YouTube, Facebook and Instagram.

- A new video goes out about an hour after it is public on YouTube. At least 45 minutes lie between two videos.
- Old videos follow at 8, 10, 12, 13, 15, 16, 19 and 21 o'clock, the most viewed first. A file that is only in Google Drive is brought back for it.
- All shows go, also the ones for kids (Facebook and Instagram have no "made for kids" mark). Videos over 90 seconds and wide
  videos go out as a normal video on Facebook and as a Reel on Instagram. Over 15 minutes stays out.
- The text ends with a YouTube line: the video's link on Facebook, the channel's @name on Instagram, where links in the text
  cannot be tapped. Put the channel link in the Instagram bio.
- A failed post is tried again for two days. After 3 errors in a row the posting stops, and the Inbox says why.
- A video stays on this computer until it is on both, for at most 14 days (an old one: 14 days from the switch-on).

## Good to know

- A Reel is public at once (when the Meta app is Live). There is no private or scheduled post here.
- Facebook takes Reels from 3 to 90 seconds; longer or wide ones become normal videos. Instagram takes Reels up to 15 minutes.
- Limits per 24 hours: 30 Reels on a Page, 100 posts on Instagram.
- Post a video before it is cleaned from this computer: that happens one day after it is public on YouTube and safe in Drive.
- When the sign-in ends (for example after a new Facebook password), the Inbox shows **Reconnect Facebook and Instagram**.
- When an answer from Meta is lost, the app first asks what happened to the last upload. It does not post twice.
- Changing `ENCRYPTION_KEY` or `AUTH_SECRET` disconnects the account.
