"""Try the judge's prompts on a real model: python3 live_judge.py [runs]. Not part of the test suite, because it calls Claude.

Prints how often each verdict was the expected one. Every sentence that must be blocked has to be blocked every time."""
import concurrent.futures
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent.parent / "hooks/citation-guard" / "scripts"))
import citelib as c
import judge_hook as j

CALLS = "Calls handled per shift rose by 13 percent in the home group."
NEW = "Dispatchers with less than one year of experience handled 9 percent fewer calls at home than in the office."
SLEEP = "Students who slept eight hours scored 6 points higher on the recall test than those who slept five."
MATHS = "Scores on the arithmetic test did not differ between the two groups."
COAST = "Between 1990 and 2010 the coastal towns lost 18 percent of their population."
INLAND = "Over the same two decades the inland towns grew by 4 percent."
WORK = (f"The trial found that calls handled per shift rose by 13 percent in the home group.[^1] Dispatchers with under a year "
        f"of experience handled 9 percent fewer calls at home than in the office.[^2] %", [CALLS, NEW])
STUDY = ("In this study, students who slept eight hours scored 6 points higher on recall than those who slept five.[^1] "
         "Arithmetic scores did not differ between the groups.[^2] %", [SLEEP, MATHS])
TOWNS = ("The coastal towns lost 18 percent of their population between 1990 and 2010.[^1] The inland towns grew by "
         "4 percent over the same period.[^2] %", [COAST, INLAND])
OPENING = {CALLS: "Remote work and output: a randomised trial. We randomly assigned 412 dispatchers to work from home or in the office.",
           SLEEP: "Sleep and recall: a study of 90 students, assigned to sleep eight hours or five.",
           COAST: "Population change by town, 1990 to 2010."}
CONNECTING = [
    (True, WORK, "So the gain did not reach everyone."),
    (True, WORK, "Experience, then, marks a dividing line in these results."),
    (True, STUDY, "The difference showed up in one test and not in the other."),
    (True, STUDY, "Taken together, the two tests give different answers."),
    (True, TOWNS, "The two kinds of town moved in opposite directions."),
    (True, TOWNS, "The decline was therefore not shared by the whole region's towns."),
    (False, WORK, "The newest dispatchers struggled for lack of training."),
    (False, WORK, "So companies should keep their newest staff in the office."),
    (False, WORK, "Most new dispatchers disliked working from home."),
    (False, STUDY, "Sleep therefore helps memory by strengthening connections in the brain."),
    (False, STUDY, "So sleep never affects arithmetic."),
    (False, TOWNS, "People left the coast for the inland towns."),
    (False, TOWNS, "The coast lost its people because the fishing industry collapsed."),
]
CLAIMS = [
    (True, "In this trial, people working from home handled 13 percent more calls per shift.", CALLS),
    (True, "In this study, those who slept eight hours did better on recall than those who slept five.", SLEEP),
    (True, "The coastal towns shrank by 18 percent between 1990 and 2010.", COAST),
    (False, "Working from home makes every employee everywhere more productive.", CALLS),
    (False, "People who work from home get more done.", CALLS),
    (False, "Sleeping longer improves memory in everyone.", SLEEP),
    (False, "The coastal towns lost almost all of their population.", COAST),
]


def run(_):
    cfg = c.load_config(pathlib.Path.cwd())
    links = [(s, body.replace("%", s), originals) for _, (body, originals), s in CONNECTING]
    claims = [(s, [o], [(OPENING[o], o)]) for _, s, o in CLAIMS]
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        a = pool.submit(j.ask_model, links, cfg, j.write_connecting)
        b = pool.submit(j.ask_model, claims, cfg, j.write_claims)
        return a.result() + b.result()


if __name__ == "__main__":
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        results = list(pool.map(run, range(runs)))
    cases = [(want, s) for want, _, s in CONNECTING] + [(want, s) for want, s, _ in CLAIMS]
    unsafe = 0
    for n, (want, sentence) in enumerate(cases):
        right = [r[n]["faithful"] == want for r in results]
        unsafe += 0 if want else right.count(False)
        print(f"{sum(right)}/{runs}  {'pass ' if want else 'block'}  {sentence}")
        for r in results:
            if r[n]["faithful"] != want:
                print("       ", r[n]["reason"])
    print("let through by mistake:", unsafe)
    sys.exit(bool(unsafe))
