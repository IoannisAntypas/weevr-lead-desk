# Study Radar Drafter: v6.1 fixes

*For grokbot (Study Radar Drafter). Adds to "Writing rules v6" in the Lead Desk v2 build plan. Where the two disagree, this file wins. Supersedes `grokbot_dm_drafting_instructions.md` (v5). Updated 29 Nov: every message now says Weevr is survey analysis, and S3 is curious rather than blunt. Re-run the 21 original drafts and the 5 test drafts through these rules.*

## What went wrong in the first five v6 drafts

1. **The middle line says nothing.** "In front of a client, what sits under that number is in the survey" has no person, no moment and no consequence. That line is where the reader decides whether this matters to them.
2. **The third line repeats the first.** "Every big study has a slide 143" followed by "Every large study runs into this."
3. **The Weevr line is too long** at 20+ words, and it never says Weevr is for survey analysis.
4. **The name comes at the end of line 1** ("…gut instinct, Roger."), which reads like a mail merge.
5. **"I built the engine" means nothing to a stranger.** Yiannis's email must say who he is in one clause.
6. **The plan's example sentences were pasted, not filled in.** S3 and S4 copy the plan word for word ("this is the offer").
7. **S3 assumes country cuts exist** without checking the card's `cuts missing` field, and reads as abrupt.
8. **Full formal study names are repeated** ("the Mercer Marsh Benefits People Risk report"). Use the short name people actually say.

## Paste-ready block

> **WEEVR DRAFTING v6.1.** Applies to every Weevr draft (S0–S5, W1, W2).
>
> 1. **Name first.** Start with the first name, then the hook: "Roger, 71% of…". Never put the name at the end of a sentence.
> 2. **Hook: 15 words max.** For the `study` opener, quote the stored key finding as stored (same figure, same wording) and name the study. Don't reinterpret it.
> 3. **The middle line is a scene.** It names who (a client, their board, a journalist, their CEO), the moment (asks, challenges, quotes it back) and what goes wrong. One or two short sentences. Patterns that work:
>    - "The next question a client asks is [a specific follow-up]. That answer is usually in the file, not the report."
>    - "The day a client challenges a [short study name] figure, someone has to show how it was worked out."
>    - "At 200 slides, the loudest chart wins."
>    Never write an abstract line like "what sits under that number is in the survey".
> 4. **Each sentence says something new.** The pull back never repeats the hook. No two sentences start with "Every".
> 5. **Every message says Weevr is survey analysis.** Use one of these lines, word for word:
>    - S1, `study` opener: "Weevr pulls it out and ranks every survey finding by statistical strength."
>    - S1, `fear` opener: "Weevr ranks every survey finding by statistical strength, so slide 143 comes first."
>    - S2: "Weevr is survey analysis where every figure is computed, never generated."
>    - S3 and anywhere a full description is needed: "Weevr is for: survey analysis where every figure is computed, not generated, and every finding is ranked by statistical strength."
>    Never write "without hallucinations", "zero hallucinations" or "statistical significance".
> 6. **The ask:** "Worth 60 seconds?" in a DM. "Want the 60-second walkthrough? Just reply yes." in an email. S3 and S4 have no ask beyond the offer itself.
> 7. **S2 introduces Yiannis in one clause:** "Gurpreet mentioned he'd been in touch. I'm his co-founder: an ex-FT data journalist, and I built Weevr's statistics engine."
> 8. **S3 is curious, not blunt.** Open with "[Name], one thing I've been curious about:" and ask about the cut listed in the card's `cuts missing`. Then add the S3 Weevr line from rule 5. If `cuts missing` is empty, or the study covers one market, ask instead: "[Name], one thing I've been curious about: when the [short study name] data lands, how long does it take to get to a first story you'd stand behind in front of a client?"
> 9. **Fill the slots; never paste example sentences.** Examples show the shape. The study name, finding and cut come from the card. Use the short study name in the body and subject ("People Risk", "the AI Pulse"), and the full name at most once.
> 10. **Plain text.** Put a blank line between parts. Sign off with the sender's first name: "Gurpreet" on DMs, "Yiannis" on emails. The greeting and sign-off don't count toward the length limit.
> 11. **Kept from v5:** figures and findings only from the same stored row. Never "your survey" unless the contact is a credited author. Never compare editions or mention change in points. Never mention next-edition dates or that we track publishing.
>
> **Before saving, check all six. Any "no" means rewrite:**
> - Does the middle line name who, the moment, and what goes wrong?
> - Does every sentence say something the previous one didn't?
> - Does the message say Weevr is survey analysis, using a line from rule 5?
> - Would the message break if another company's name were swapped in? (It should.)
> - Does it read as a peer asking, not a salesperson pushing?
> - Does the lint pass?

## The five test drafts (reference examples)

**1. Roger, S1 A (LinkedIn DM, 53 words).** Check "fall back on gut instinct" matches the stored finding's wording.

```
Roger, 71% of leaders in the Global Talent Analytics Survey fall back on gut instinct.

The next question a client asks is what the other 29% do differently. That answer is usually in the file, not the report.

Weevr pulls it out and ranks every survey finding by statistical strength. Worth 60 seconds?

Gurpreet
```

**2. Roger, S1 B (LinkedIn DM, 42 words)**

```
Roger, every big study has a slide 143.

It's the finding that mattered, buried under 142 that didn't, and at 200 slides the loudest chart wins.

Weevr ranks every survey finding by statistical strength, so slide 143 comes first. Worth 60 seconds?

Gurpreet
```

**3. Anca, S2 A (email, 63 words)**

```
Subject: People Risk, the numbers

Anca,

Gurpreet mentioned he'd been in touch. I'm his co-founder: an ex-FT data journalist, and I built Weevr's statistics engine.

The day a client challenges a People Risk figure, someone has to show how it was worked out. If a chatbot touched the analysis, nobody can.

Weevr is survey analysis where every figure is computed, never generated. Want the 60-second walkthrough? Just reply yes.

Yiannis
```

**4. Roger, S3 A (LinkedIn DM, 56 words).** Only if the card's `cuts missing` lists country cuts. Otherwise use the fallback question in rule 8.

```
Roger, one thing I've been curious about: did the country cuts from the Global Talent Analytics Survey ever get published, or are they still sitting in the file?

If they're still in the file, that's what Weevr is for: survey analysis where every figure is computed, not generated, and every finding is ranked by statistical strength.

Gurpreet
```

**5. Anca, S4 A (email, 54 words)**

```
Subject: a 48-hour test

Anca,

An offer rather than a pitch. Send me the data file from one past survey, People Risk or any other, under NDA. Within 48 hours I'll send back the ten strongest findings that never made the report.

If there's nothing new, I'll say so, and you'll know the team got everything out of it.

Yiannis
```
