# Process design kits

Every folder here is one complete kit: its `pdk.toml` (what rhythmock reads,
described in `rhythmock/docs/PDK_GUIDE.md`) and the kit files it names (tech
file, layer map, cell library, rule deck, models).

* `freepdk45/` is the free FreePDK45 kit with the Nangate cell library, the
  default. It is the **only** folder here that git keeps.
* **Every other folder here is ignored by git** (see `.gitignore` in the Rhythmock folder), so a
  confidential kit put here never reaches the repository. Put a kit in its own
  folder, for example `USER-DATA/ProcessDesignKit/mykit/`, then check it with
  `pixi run rhythmock --pdk mykit doctor`.

See the kits and pick one for a workspace:

    pixi run rhythmock pdk list
    pixi run rhythmock workspace new MyWork --pdk mykit
    pixi run rhythmock -w MyWork pdk show
