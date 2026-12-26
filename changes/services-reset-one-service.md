### Fixed

- `phlo services reset NAME` deletes the data of that service; before, it kept the volume and said that the reset was complete
- phlo-pandera: `phlo schema generate --from workflows...` finds the files of the project
- `phlo.helpers` works in a script of your own inside a project; before, it said that no query engine was selected
