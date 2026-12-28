# Distrava update video: script

**Length:** 5 minutes · **Where:** YouTube · **Covers:** October to December 2026

Edit anything. **Say** is what you read out loud, **Show** is what's on screen,
and **My notes** is empty space for you.

**Title ideas**
- I rebuilt my running app: now it has a coach and runs on my iPhone
- My running app said I ran 400 m in 18 seconds
- Building my own Strava alternative: what's new since October

---

## 1. Hook (0:00–0:30)

**Show:** the old 400 m record as big text, "0:18". Then the Records page today.

**Say:**

> My own running app told me I ran 400 meters in 18 seconds. That's more than
> twenty seconds faster than the world record. I'm not that fast. The data was
> wrong, and fixing it was one of my first jobs this October. Since then the app
> got a gym log, a coach, and it now runs on my iPhone. Let me show you.

**My notes:**


## 2. What Distrava is (0:30–1:00)

**Show:** Dashboard, slow scroll. Open one run and pass over the charts.

**Say:**

> If you're new here, this is Distrava. It's a training app for people who run
> and also go to the gym. It's free and open source. There's no account and no
> subscription, and your data stays in one file on your own device. You bring in
> your workouts from Apple Health, and it gives you records, heart rate zones,
> training load and race predictions.

**My notes:**


## 3. Numbers you can trust (1:00–1:45)

**Show:** Records page. Then the Dashboard: click "What is this?" on training
load and leave the explanation open for a moment.

**Say:**

> First, the numbers. Those 18 seconds came from old workouts where the distance
> was saved in big chunks, so the app read it as a sprint. Now it finds those
> jumps and removes them. My 400 went from 18 seconds to 1:34, which sounds a lot
> more like me.
>
> Then I checked every number on the dashboard against research. Some were wrong,
> so I fixed them. One had no good source, so I deleted it. And now you can click
> "What is this?" and see what a number means and where it comes from.

**My notes:**


## 4. The week and the gym (1:45–2:20)

**Show:** Coach page. Drag a session to another day. Open a gym session and swap
an exercise. Point at the Week check.

**Say:**

> Next, the gym. This is my training week, runs and gym together. I can drag a
> session to another day, swap an exercise, or write down my sets if I want to.
> When I import a run, the app finds the session I planned and I
> just confirm it.
>
> There's also a week check. If I put heavy legs right before a hard run, it tells
> me. And if I miss a day, nothing turns red. Life happens.

**My notes:**


## 5. The coach (2:20–3:40)

**Show:** the goal setup questions, a few seconds each. Then press "Plan this
week", speed up the wait, and let the to-do list be seen. Show the preview on the
board, press Accept, then Undo.

**Say:**

> And this is the biggest update: the coach. First I tell it what I want. Only one
> question is required, and I can skip the rest.
>
> Then I press "Plan this week". You can watch it work. It looks at my goal and at
> what I really did in the past weeks, it writes its own to-do list, and it checks
> the plan before it shows it to me.
>
> Nothing changes until I say yes. This is only a preview. I can accept it, discard
> it, or accept it now and undo it later.
>
> I had one important rule when I built this: the AI never does the math. Normal
> code calculates every number, and the AI only suggests and explains. If it writes
> a number it wasn't given, the app sends the answer back.
>
> You use your own API key, and the app shows you what each month costs. When you
> ask the coach something, that request goes to the AI provider. That's the only
> time your data leaves your device, and without a key the rest of the app still
> works.

**My notes:**


## 6. On my iPhone (3:40–4:20)

**Show:** screen recording from the phone: Today, Activities, one run, the Coach
week, then the chat.

**Say:**

> The last one is my favorite. Distrava now runs on my iPhone. I didn't rewrite
> it. It's the same Python code, packed inside an iPhone app, with new screens made
> for the phone.
>
> I sent the first version to myself with TestFlight, opened the coach page, and no
> button worked. One line of code was catching every tap. So I fixed it, and now
> there's a test that taps the screen like a person does.

**My notes:**


## 7. What's next and goodbye (4:20–5:00)

**Show:** the roadmap page (`docs/roadmap.html`), then you on camera.

**Say:**

> What's next? Right now I'm testing Apple Health on the phone, so new workouts
> come in without exporting a file. It's not ready yet: my last test crashed, and
> I'm working on it. After that, I want the coach to read the plan from my personal
> trainer.
>
> The code is on GitHub, and the link is in the description. If you run and lift
> too, tell me in the comments: what do you want your training app to do? Thanks
> for watching, and see you in the next one.

**My notes:**


---

## Before you record

Your local `dev` branch doesn't have the iPhone work. `main` has everything in
this script, so film from there:

```bash
git switch main && git pull
```

Use a copy of your database, so accepting a coach plan on camera doesn't change
your real week:

```bash
sqlite3 data/fitness.db ".backup data/video-demo.db"
DISTRAVA_DATABASE_URL="sqlite:///./data/video-demo.db" python run.py
```

To film the phone screens on the Mac, add `DISTRAVA_LAYOUT=phone` before
`python run.py` and make the window narrow.

- [ ] The copy still shows your **real** health data. Choose which runs to show.
- [ ] Don't show a run's route map if it starts at your home.
- [ ] Keep the API key part of Settings off screen.
- [ ] The button says "Plan the rest of this week" if the week has already
      started. Film on a Monday or change the line.
- [ ] Try "Plan this week" once before filming. It's a real, paid request.
- [ ] Check section 7 on the day: if Apple Health works by then, change the text.
- [ ] Check the GitHub page is ready for visitors.

## YouTube description

> Everything new since October in Distrava, my free and open source training app for
> running and gym: numbers checked against research, a weekly plan, a coach that
> asks before changing anything, and the first iPhone version.
>
> Code: https://github.com/Fernando12filho/distrava
>
> 0:00 400 meters in 18 seconds
> 0:30 What Distrava is
> 1:00 Numbers you can trust
> 1:45 The week and the gym
> 2:20 The coach
> 3:40 On my iPhone
> 4:20 What's next

Fix the times after editing the video.

## Ideas I left out

Swap one in if you want to cut something else:

- The coach can plan several weeks in one request.
- After 10 or more days off, the app offers an easier week and you pick how much.
- Weekly hard sets for each muscle group.
- The coach keeps working when you leave the page.
- The project has more than 1,000 automatic tests.
