# Process design kits

Every folder here is one complete kit, stored in labeled folders:
`technology/`, `design_rules/`, `cell_library/`, `device_models/` and
`reference/`. rhythmock reads the files from them every time; putting a file in
its folder is all it takes. The kit's `pdk.toml` holds only the settings that
cannot be found by looking (`rhythmock/docs/PDK_GUIDE.md`).

* `freepdk45/` is the free FreePDK45 kit with the Nangate cell library, the
  default.
* `gf180mcu/` is the free GF180MCU kit (180 nm), with the kit's own
  parametric cells (transistors drawn by the kit's program from their sizes).
* Only these open-source kits are kept by git, each named in `.gitignore`.
* **Every other folder here is ignored by git** (see `.gitignore` in the Rhythmock folder), so a
  licensed (commercial) kit put here never reaches the repository. Make a kit's folder
  with `pixi run rhythmock pdk new mykit`, put its files in, then check it with
  `pixi run rhythmock --pdk mykit doctor`.

See the kits and pick one for a workspace:

    pixi run rhythmock pdk list
    pixi run rhythmock workspace new MyWork --pdk mykit
    pixi run rhythmock -w MyWork pdk show
