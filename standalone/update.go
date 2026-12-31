package main

import (
	"errors"
	"fmt"
	"os"
	"path"
	"path/filepath"
	"slices"
)

const updateHelp = `Usage: phlo self update

Replaces the phlo program with the newest one. Projects keep the phlo that they have,
until you run phlo upgrade plan in them.
`

// update puts a newer program in place of this one. The newest is always at one address, as the
// small program that downloads its own pack. So the single file becomes the small one.
func update(args []string) (int, error) {
	if len(args) != 1 || args[0] != "update" {
		if slices.Contains(args, "--help") || slices.Contains(args, "-h") {
			fmt.Print(updateHelp)
			return 0, nil
		}
		say(updateHelp)
		return 2, nil
	}
	program, err := os.Executable()
	if err == nil {
		program, err = filepath.EvalSymlinks(program)
	}
	if err != nil {
		return 1, err
	}
	now, err := sourceOf(program)
	if err != nil {
		return 1, err
	}
	address := now.newest
	if address == "" {
		return 1, errors.New("this phlo was built without an address to update from")
	}
	if other := os.Getenv("PHLO_INSTALL_ADDRESS"); other != "" {
		address = other + "/latest/" + path.Base(address)
	}
	got := filepath.Join(filepath.Dir(program), fmt.Sprintf(".phlo.%d", os.Getpid()))
	next := got + ".new"
	defer os.Remove(got)
	defer os.Remove(next)
	if code, err := curl("Looking for a newer phlo", address, got, 0); err != nil {
		return 1, err
	} else if code != 0 {
		return 1, fmt.Errorf("cannot download %s, so nothing has changed", address)
	}
	newest, err := sourceOf(got)
	if err != nil {
		return 1, fmt.Errorf("%s is no phlo program, so nothing has changed", address)
	}
	same := now.id == newest.id
	if now.small {
		a, err := checksum(got)
		if err != nil {
			return 1, err
		}
		b, err := checksum(program)
		if err != nil {
			return 1, err
		}
		same = a == b
	}
	if same {
		fmt.Printf("phlo is already the newest, %s\n", now.id)
		return 0, tidyUp(now.id)
	}
	b, err := os.ReadFile(got)
	if err != nil {
		return 1, err
	}
	if err := create(next, b, 0o755, os.O_EXCL); err != nil {
		return 1, err
	}
	// Gets its pack ready while the old program is still in place. Outside a project, which would
	// answer with its own phlo.
	if code, err := run([]string{next, "--version"}, "/", nil, true); err != nil || code != 0 {
		return 1, errors.New("the new phlo could not be set up, so nothing has changed")
	}
	if err := os.Rename(next, program); err != nil {
		return 1, err
	}
	fmt.Printf("Updated phlo from %s to %s\n", now.id, newest.id)
	if err := tidyUp(newest.id); err != nil {
		return 1, err
	}
	fmt.Print("\nNew projects start with it. To upgrade a project you have, run in its folder:\n\n  phlo upgrade plan\n")
	return 0, nil
}

func tidyUp(keep string) error {
	removed, err := tidy(keep)
	if removed == 1 {
		fmt.Println("Removed 1 older version that no project uses")
	} else if removed > 1 {
		fmt.Printf("Removed %d older versions that no project uses\n", removed)
	}
	return err
}
