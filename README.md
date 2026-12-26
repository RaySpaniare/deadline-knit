# Deadline Knit

Deadline Knit is a personal read-only agent that turns one GitHub repository’s open issues and pull requests into a brief. It identifies explicit deadlines, critical and blocked labels, your assignments, and stale items. The board explains why a task is in **Now**, **Next**, or **Waiting**. Set items aside in your browser and restore them whenever you need them.

![Deadline Knit local demo showing five sample tasks](demo.png)

[Short browser walkthrough](walkthrough.gif)

## Run the demo

Use Python 3.13 and its standard library.

```sh
python server.py
```

Open [the local demo](http://127.0.0.1:8080). The demo uses five fictional assignments with a fixed December 26 clock. Set aside issue #27 and then restore it to see how the browser stores your view. The sample data covers overdue, imminent, upcoming, blocked, and unprioritized work.

```sh
python verify.py
```

The integration test covers the HTTP board, deterministic demo ordering, date parsing, a loopback mock of the GitHub gateway, read-only path selection, absence of outgoing auth headers, caching, and unknown routes. An Edge browser check exercised setting a task aside, preserving it across refresh, restoring it, and fitting the board on a 390-pixel viewport.

## Run on a Sprite

Use the Fly.io Free plan only while you have welcome credit or a confirmed no-charge allowance. Fly.io requires a signed-in account and a GitHub connector enabled for the Sprite. The local demo has been verified. This worktree has not been deployed to a live Sprite.

1. Sign in with `fly auth login` and confirm available Free-plan credit.
2. Create one Sprite in your personal Fly organization and upload the public source.

   ```sh
   fly sprites create -o MY_ORG deadline-knit --skip-console
   git archive --format=tar -o /tmp/deadline-knit.tar HEAD
   fly sprites file push -o MY_ORG -s deadline-knit /tmp/deadline-knit.tar /tmp/deadline-knit.tar
   fly sprites exec -o MY_ORG -s deadline-knit -- sh -lc 'mkdir -p /home/sprite/deadline-knit && tar -xf /tmp/deadline-knit.tar -C /home/sprite/deadline-knit'
   ```

3. In the Fly.io dashboard, add the GitHub connector for this Sprite. If available, allow only `GET /repos/OWNER/REPO/issues` and leave account credentials in the Fly gateway. Confirm that the connector reports `connected`.

   ```sh
   fly sprites connectors find github -o MY_ORG -s deadline-knit --json
   ```

4. Register the app with your actual target repository and GitHub name. Keep private-repository briefs on a private Sprite URL. Use a public sample repository for any public live demo.

   ```sh
   fly sprites services register -o MY_ORG -s deadline-knit http --port 8080 --      python3 /home/sprite/deadline-knit/server.py --mode gateway --repo OWNER/REPO      --owner GITHUB_LOGIN --host 0.0.0.0 --port 8080
   fly sprites info -o MY_ORG deadline-knit
   ```

The gateway mode runs `sprite-env connectors find github`, sends read-only requests via the returned Gateway URL, and caches the brief for one minute. It reads at most 300 open records. A title or body can carry dates in the form `Due: YYYY-MM-DD` or `Deadline: YYYY-MM-DD`. The app does not modify the repository or expose a generic connector endpoint.

## Hack-mas handoff

The organizer requires a project built during the event, a live Sprite using at least one connector, a link to the code and short demo, and a social post tagging @flydotio. One entry per person. The deadline is before 2027-01-02 08:00 UTC, or 16:00 Beijing time. The official FAQ does not list mainland China among excluded jurisdictions and reserves case-by-case screening. [Hack-mas rules and eligibility](https://fly.io/hackmas/#hackmas-eligibility)

> Demo caption draft for Muse. I built Deadline Knit, a triage agent that puts GitHub work into Now, Next or Waiting and explains each decision. It uses a read-only Sprites GitHub connector and keeps API credentials in the gateway. @flydotio

[Sprites quickstart](https://docs.fly.io/sprites/quickstart/) · [Connector docs](https://docs.fly.io/sprites/sprites-2/connectors/) · [Free-plan limits](https://docs.fly.io/about/free-plan/)
