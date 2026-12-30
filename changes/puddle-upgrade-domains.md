### Fixed

- phlo, Observatory: Upgrading a project without containers, such as a puddle, moves its code into a folder for each domain. The upgrade stopped at "Start the services" and went back. If the services do not start, every file goes back to its old place.
- phlo, Observatory: An upgrade that did not work shows phlo's whole message, and not only its last three lines.
- Observatory: "Put the packages of before back" shows as done when it worked, as do the other steps that put things back.
