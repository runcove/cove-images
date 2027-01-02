# The nights

Every night all images are built with that day's versions, checked, and published if something in them is new. `versions.py` works
the versions out, `rules.py` says what a night may change, `bundle.py` carries them as one file, `published.py` reads what is in
the registry. The coding agents (Claude Code, Codex and the others) do **not** move at night: a pull request brings newer ones.

GitHub doesn't promise to start a schedule, so `publish.yml` has three times a night, and the first run that comes is the night.
The others end at once as "Already done". After a red night the next time tries again, once; the loaded images follow each night of the
small ones, and a red one of theirs is tried again once too. `turn.py` decides that, and a push doesn't count as a night.
To build another night by hand, start one of these runs again on its page ("Re-run all jobs"): that always builds.

## Taking back a bad night

A label is never deleted or moved. A bad image is passed over, and a new one takes its place.

**First, when nobody knows yet what is wrong:** set the repository's variable `PUBLISH_NIGHTLY` to `no` (Settings, Secrets and
variables, Actions) and cancel runs of `publish` and `publish-large` that are at work. Nights then build and publish nothing. Whoever may change
the repository's settings can do that. Merge nothing but this page's pull request meanwhile: a push still publishes, and then with main's own, older versions.
Set it to `yes` again once the pull request is merged.

**Then one pull request:**

1. **Which images have it?** In a clone of main, `<since>` being the day of the first bad night:

       .github/cosign.sh /tmp/cosign
       export COSIGN=/tmp/cosign
       python3 shared/night/published.py with runcove <since> bat 1.10.0       # a tool, or a package with its whole version
       python3 shared/night/published.py with runcove <since> debian-13-slim 2027-01-02.3   # that image and the loaded ones on it

   It looks at every label of every image, pushes too, and prints the lines for the list. `night.json` in an image's versions file
   names what moved that night, by the name to use here. A fault that is no version (the build itself was wrong) is for you to find.
2. **`taken-back.tsv`:** put these lines at its end, and write the reason behind them. An image that has the fault and is not in
   the list counts as good: a loaded one can be built on it, and a `latest` that is on it stays there.
3. **`not-these.tsv`:** a line for the bad version, such as `bat<tab>1.10.0<tab>reason`. Without it the next night takes the same one
   again. For a package of the distribution the line names the image and `*`, one line for each image: its packages are then those of main's
   own files until the line goes, **so take it out again** once the distribution has a good version. The builds look at this list too, not
   only the job that works the versions out.
4. If main's own pins name the bad version, put the one before there.

The tests refuse a line that would do nothing, and main's pins with a version that is in the list.

Once it is merged, `take-back.yml` moves `latest` of each loaded image in the list back to its newest good one, after checking that
one's signature. That takes some minutes and builds nothing. An image that has no good one left is named, the others move, and the run
ends red. The next night starts from the versions of the newest good night, passes over what `not-these.tsv` names, and publishes under
a new, higher label. All images of a night share one file of versions, so a night with one line in the list is no start any more, and
neither is what was published after it from a commit that did not have the line yet. Small and loaded images count each for themselves.

**Then look:** the run of `take-back` is green; `oras resolve ghcr.io/runcove/cove-<image>:latest` is the checksum of the good label; the next
night's report says that the version was passed over. The merge publishes nothing by itself when the recipe has not changed since the good image.

**A bad coding agent** goes back by an ordinary change to its pins, since no command takes an older version of it:
[AGENTS-AND-BROWSERS.md](../large/AGENTS-AND-BROWSERS.md) says how. The images that have it are found and put on the list as above.

**Who has to hear of it:**

- Who follows `latest` gets the good image with the next pull, without doing anything.
- Who has named a label or a checksum keeps the bad image: **a label in the list still works.** So they have to be told: by a
  security advisory of this repository when the image is dangerous, and directly those we know to build on ours. Its signature stays good too. `taken-back.tsv` is the public
  list to compare with.
- VMs made from the image don't change. They have to be made anew.

Small images have no `latest`; who uses one names a label or a checksum. To delete an image for good (a secret in it, say), its
owner has to log in to the registry. No workflow can.
