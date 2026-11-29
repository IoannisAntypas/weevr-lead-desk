Writing rules v6
Save this section word for word as writing_rules_v6.md, and put the checks below into lint.py. Study Radar Drafter loads the rules file. Lead Desk runs the checks on every draft and shows a pass or fail badge. The v5 rules are retired.
Every message has four parts
Hook: the first line, under 15 words. One specific fact about this person or their study. If it would still work with another company's name in it, rewrite it.
Lede: 1–2 lines on what goes wrong for them in front of their bosses or clients if nothing changes. Write it as a consequence, never as criticism of their work.
Pull back: 1–2 lines. Zoom out ("every big study does this"), then make one Weevr claim that removes the risk.
Ask: one easy line, such as "Want the 60-second walkthrough?" Send the video only after they say yes.
What to open with (use the first one that applies)
known: someone we know. A founder knows them, or can name a mutual contact.
together: something we did together, such as an event, a past employer (FT, FT Longitude, iResearch, PA Consulting, S&P) or a project.
trigger: something just changed for them, such as a new role, a promotion, a departure, a launch, or a public post in the last 30 days.
study: their study's key finding, or the cut they didn't publish.
fear: nothing personal applies, so use "Every big study has a slide 143."
Study Radar fills study. The founders fill known, together and trigger on the prospect page. Each draft records which one it used as hook_type.
Weevr lines to use
Their fear
The line
The finding that mattered was buried
Weevr ranks every finding by statistical strength, filtered to your research goal
Being wrong in public
Every figure is computed by a statistics engine, never generated
AI making numbers up
Figures are computed, not generated
Paying for data and using a fraction
Run the market and segment cuts yourself, the same day, with no new invoice
Losing pitches on turnaround (agencies)
First narrative on day one, so the weeks go into the story
Checks (in lint.py; a failing draft shows a red badge and must be fixed before sending)
Length: connection note at most 200 characters; LinkedIn DM at most 60 words; email at most 80 words; subject at most 5 words.
After the greeting, the first word isn't "I" or "We".
Never use: "I wanted to reach out", "hope you're well", "end-to-end", "platform that supports", "15 minutes", "within an hour", "would be good to understand", "Not built on LLMs", "huge undertaking".
At most one figure or finding, and it's either theirs or the approved proof point.
No links or video until they've replied.
Client names only from approved_claims.md, which Yiannis keeps. Until he fills it in, use no client names.
What each step says
New (cold) prospects:
Step
Who, channel
Day
What it says
S0
Gurpreet, connection request
0
A note only if the opener is known, together or trigger. Otherwise no note.
S1
Gurpreet, DM
1–2 days after they accept
The four parts, with the best opener available.
S2
Yiannis, email
4
From the technical founder: "Gurpreet mentioned he'd been in touch. I built the engine." Uses the wrong-in-public or AI-made-it-up fear.
S3
Gurpreet, DM
8
One blunt question about their study, written like a reply: "Did the [study] country cuts ever get published, or are they still in the file?"
S4
Yiannis, email
12
The 48-hour teardown: "Send me one past study's file under NDA. Within 48 hours I'll send back the ten strongest findings that never made the report. If there's nothing new, I'll say so."
S5
Yiannis, email
21
A two-line break-up email. The teardown offer stands.
Warm prospects (they've seen a demo, trialled Weevr, or went quiet mid-conversation):
Step
Who, channel
Day
What it says
W1
Yiannis, email
0
The candour email: "When we showed you Weevr in [month], it wasn't our best. Since then: [three changes]. I'd like a second shot: 20 minutes, with data like yours."
W2
Gurpreet, DM
5
A short nudge that refers to Yiannis's email.
The candour email is for warm prospects only. A cold prospect has never seen us.
Two versions of each step
Each step has an A and a B version. They differ in opener or fear (for example study against fear), never just in the wording of the first sentence.
Draft format
One JSON object per draft: prospect_id, task_id, step, version, channel, subject (email only), body, hook_type, fear, word_count, lint_pass, lint_failures.
Examples
S1, opener study (Harvey Lewis, EY US AI Pulse, sample of 534): Harvey, 98% of AI-investing leaders say token costs made them rethink, yet only 64% track usage. That gap is the best story in the AI Pulse. Your readers' next question is which leaders sit in it, and that answer is likely in the file, not the report. Weevr pulls it out and ranks it by statistical strength. Worth 60 seconds?
S1, opener fear: Every big study has a slide 143: the finding that mattered, buried under 142 that didn't. At 200 slides the loudest chart wins. Weevr ranks every finding by statistical strength and keeps what answers your research goal. Every figure computed, none generated. Want the 60-second walkthrough?
