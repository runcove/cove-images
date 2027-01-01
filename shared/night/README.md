# The nights

Every night all images are built with that day's versions, checked, and published if something in them is new. `versions.py` works
the versions out, `rules.py` says what a night may change, `bundle.py` carries them as one file, `published.py` reads what is in
the registry. The coding agents (Claude Code, Codex and the others) do **not** move at night: a pull request brings newer ones.

## Taking back a bad night

A label is never deleted or moved. A bad image is passed over, and a new one takes its place. One pull request does it:

1. **`taken-back.tsv`:** a line for each bad image and label: also those of the nights and pushes after it that still have the fault. A
   bad small image: also the loaded ones built on it.
2. **`not-these.tsv`:** a line for the bad version, such as `bat<tab>1.1.0<tab>reason`. Without it the next night takes the same one
   again. For a package of the distribution the line names the image and `*`: its packages are then those of main's own files until the
   line goes. The builds look at this list too, not only the job that works the versions out.
3. If main's own pins name the bad version, put the one before there. The tests refuse the pull request without that.

Once it is merged, `take-back.yml` moves `latest` of each loaded image in the list back to its newest good one, after checking that
one's signature. That takes some minutes and builds nothing. An image that has no good one left is named, the others move, and the run
ends red. The next night starts from the versions of the newest good night, passes over what `not-these.tsv` names, and publishes under
a new, higher label. All images of a night share one file of versions, so a night with one line in the list is no start any more, and
neither is what was published after it from a commit that did not have the line yet. Small and loaded images count each for themselves.

**When nobody knows yet what is wrong:** first set the repository's variable `PUBLISH_NIGHTLY` to `no` and cancel a run that is at
work. Nights then build and publish nothing. Whoever may change the repository's settings can do that. Step 1 works in that state too.

**A bad coding agent** goes back by an ordinary change to its pins, since no command takes an older version of it:
[AGENTS-AND-BROWSERS.md](../large/AGENTS-AND-BROWSERS.md) says how. The images that have it are found and put on the list as above.

**Who has to hear of it:**

- Who follows `latest` gets the good image with the next pull, without doing anything.
- Who has named a label or a checksum keeps the bad image: **a label in the list still works.** So they have to be told: by a
  security advisory of this repository when the image is dangerous, and directly those we know to build on ours. `taken-back.tsv` is the public
  list to compare with.
- VMs made from the image don't change. They have to be made anew.

Small images have no `latest`; who uses one names a label or a checksum. To delete an image for good (a secret in it, say), its
owner has to log in to the registry. No workflow can.
