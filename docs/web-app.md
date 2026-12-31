# Using the web app

The [web app](https://sw23.github.io/life-model/) builds a household in a form and simulates it as you type. There is
nothing to install and no account to make: the simulation runs in your browser, and your household is never uploaded.

The first visit downloads about 26 MB, so the simulator takes a moment to start. You can edit the household meanwhile.

![The web app, with a household's form beside charts of its net worth, income and costs](../img/web-app.png)

## 1. Start a household

The app opens with a new household: one person, with a job, a bank account and a brokerage account. Replace its numbers
with yours, or choose an example under **Start from…** to look around first.

The form is on the left, and the results are on the right. Every edit runs the simulation again.

The page starts in light colors. **Dark**, at the top, switches to dark ones, and the browser remembers your choice.

## 2. Fill in the form

**Household** has the years to simulate, the [**Country**](#if-you-live-outside-the-us), and **Yearly growth**: how
fast investments, prices, pay and home values rise. Small changes to these rates make a large difference over decades.

Each person has a card of their own. Use **+ Add a person** for a spouse or partner, then tick the box under Household
if they are married, since that changes their taxes. These fields are easy to get wrong, and some are for the U.S. only:

| Field | What to enter |
|---|---|
| **Yearly spending** | Living costs only. Housing, debt payments, taxes, medical costs, health insurance and children are added from their own fields. Each person's spending adds up, so split the household's budget or give it all to one person. |
| **State** | Your state. **Other** uses a flat rate, for states the model does not have yet. |
| **Social Security at** | The age when benefits start, from 62 to 70. |
| **Social Security at full retirement age** | The monthly amount on your statement from [ssa.gov](https://www.ssa.gov/myaccount/). Left empty, it is estimated from the person's pay. |
| **Spare cash goes to** | Where money that is not spent goes. In the bank it hardly grows. |
| **Their own insurance** | What health insurance costs between retirement and Medicare at 65. Without it, an early retirement looks better than it is. |

Write decimals with a point, as in 6.5, and thousands as 70,000 or 70000. A point between thousands, as in 70.000, is
refused. A number that a field cannot take stays in it with the reason, and the simulation goes on with the number from before.

The arrows beside **Edit as text**, or at the bottom of a phone's screen, are **Undo** and **Redo**. Ctrl+Z and Ctrl+Y work
too, or ⌘Z and ⇧⌘Z on a Mac. They cover every change to the household, opening another one included, until you close or
reload the page.

Removing something also changes what depends on it. The loans on a home go with it, for example, and a joint account is only one
person's once the marriage ends. Removing a person leaves their spouse the joint accounts, and the couple's home with its mortgage
and the loans on it, whoever's card they are on. It takes everything else of that person, and the events of others that were timed
on them. The page asks before, and a message says what else changed, and its **Undo** brings everything back. On a keyboard, the next Tab
leads to the message, and Escape closes it.

**Events** are what changes along the way: buying or selling a home, a new salary, a move to another state, or a large
expense. Each happens in a year or at an age.

The amounts of an event are in the money of its year, not today's, so prices will have risen by then. The label names the year,
and a note says what $10,000 of today comes to. Two kinds need care:

- **Yearly expense** stays the same every year, so it buys less as prices rise.
- **Salary changes** starts from what the job would pay in that year with its usual raises. Until you enter another amount, it
  changes nothing: it follows the job's salary, the growth of **Pay**, and the event to another year. An amount that is exactly
  what the job would pay counts as not entered, also in a file that you open. Only **Edit as text** leaves every amount as it is.

(if-you-live-outside-the-us)=

### If you live outside the U.S.

Set **Country**, under Household. The simulation then uses that country's taxes, public pensions and accounts, and amounts
are in its currency. The form shows the fields that the country has, and each person's **State** becomes the country's own, such
as **Province**. The menu lists the regions that can be simulated.

Do this first. Changing the country keeps people, jobs, homes, debts and bank accounts with the same numbers, but it does not
convert them, and it removes what the simulator does not have for the new country, such as a 401(k) outside the U.S. A message
says what went, and **Undo** brings it back.

#### Canada

Ontario is the only province so far, and the first year must be 2026 or later. These fields are Canada's own:

| Field | What to enter |
|---|---|
| **Years in Canada since 18** | Old Age Security is paid on these: 40 years for all of it, and at least 10 for any. |
| **CPP at 65, from their statement** | The monthly amount in your [My Service Canada Account](https://www.canada.ca/en/employment-social-development/services/my-account.html). The 1,000 it starts with is only an example. Someone who gets CPP already enters what they are paid. It does not change with the pay or retirement age you enter. |
| **Room for the first year** | What you can still put into an RRSP or a TFSA this year, from the CRA's My Account. |
| **Yearly cost to 18**, **Yearly college cost** | The amounts it starts with are only examples, since there are no official ones. Enter 0 if your spending has them already. |

The Guaranteed Income Supplement is not paid. If the household's income is ever low enough for it, the
[assumptions to check](#3-read-the-results) say so. They do for a new Canadian household too,
since someone who lives on savings can have a low income.

Health costs are not simulated for Canada, so include drugs, dental care and the like in **Yearly spending**. The first year and
a half has no family benefits unless the household has your last tax returns. [Edit as text](#go-beyond-the-form) can add those, a
First Home Savings Account, the Home Buyers' Plan, or a first-time buyer's refund. [Canada](countries.md#canada) lists what is
simulated and what is not.

## 3. Read the results

The figures at the top sum up the whole simulation, and the charts below show each year.

- **Years with unpaid bills** is the one to look at first. If it is 0, the household can pay for everything under these
  assumptions. If the money runs out for good, a notice says in which year, and the charts stop there.
- **Show money in** switches between the first year's dollars and each year's own. The first year's dollars are easier to
  judge: $6.8 million in 2072 is worth $1.7 million in 2026.
- A line such as "2 assumptions to check" appears when the simulator had to assume something that matters. Open it to
  see what, and how to replace the assumption.
- **All years as a table** has the exact amounts, which the figures at the top round.

Click a year on a chart to see what happened in it: where the money came from, which bills it paid, and how the tax was
worked out. These details are always in that year's own dollars.

![The charts with 2035 selected, and the start of what happened in that year](../img/web-app-year.png)

## 4. Try a change

**Compare a change** keeps the household as it is, and shows the difference that your edits make. In the "Married homeowners"
example, choose it above the figures, then change John's **Retires at** from 60 to 58:

![The comparison: a table of both results with their difference, both lines of net worth on one chart, and the income and costs before and now side by side](../img/web-app-compare.png)

Two years less of pay leave the couple with $78,654 less in 2072, in 2026 dollars, and every bill is still paid. Your
amounts can differ a little, since tax data and rules are updated.

- Every edit counts from the same start, so change one thing at a time to see what each is worth.
- **Go back to before** undoes your changes, to try something else. **Stop comparing** keeps them.
- If the money runs out on one side, the amounts are compared up to that year.
- On a phone, a bar under the form shows the difference while you edit. Tap it to see the rest.

The comparison is still there after you close the page. **Save file** saves only the household as it is now.

:::{note}
The simulation uses the same growth every year unless the household says otherwise, and real markets do not. A plan
that only just works here may fail in practice. The command line's `montecarlo` tests a saved household against
[uncertain markets](quickstart.md#6-test-it-against-uncertain-markets).
:::

## Save your household

The app keeps your household in this browser, so it is there on your next visit. Clearing the browser's data deletes it,
and some private windows do not keep it at all. **Save file** downloads a copy, which **Open file** reads on any computer.
The file holds everything you entered, so store it as you would a bank statement.

A number is saved when you leave its field or press Enter, a second after the last digit, and when you close or leave the page or
switch to another tab or app. So if you close the page in the middle of a number, the digits typed so far are what it keeps:
look at that field on your next visit. Once you finish the number there, what depends on it comes out as if you had typed it in
one go. The line at the bottom of the page says when something is not saved yet.

If you have the page open in two tabs, a change in one shows in the other, so you can go from one to the other. When you open
another household in one of them, the other shows that one too, and **Undo** in its message brings back the one it had. A tab stops
saving and asks which household to go on with, the one from the other tab or its own, when the other tab's would take the place of
something that is only on its page: a number that you are typing, a change that the other tab does not have, or the start of a
comparison. **Undo**, in the message that follows or at the top of the page, brings back the one that you did not choose, with its
comparison.

## Go beyond the form

The form covers the common cases. **Edit as text** shows the whole household as YAML, where you can add what the form has
no field for, such as a pension, life insurance or stock compensation. The [household spec](household-spec.md) describes
every field. The form keeps what you add there.

The saved file also works with the [command line and Python](cli.md), which need life-model 0.7.0 or later to read it:

```bash
life-model run married-homeowners.yaml
life-model compare married-homeowners.yaml --set 'people[john].retirement_age=58'
```

The app opens files made for older versions too, and converts them.

## Use it with an AI agent

In a browser with [WebMCP](https://developer.chrome.com/docs/ai/webmcp), an AI agent that you run can read the household
and its results, explain a year, and make changes. It can also put another household in the place of yours, which ends a
comparison. It changes nothing while you are typing a number. You can undo what it does until you close or reload the page,
so save a household you want to keep to a file first. What the agent reads goes to its provider.
[More about the tools](https://github.com/sw23/life-model/blob/main/web/README.md#ai-agents).
