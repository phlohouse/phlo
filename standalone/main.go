// Command phlo is for a machine that has nothing yet.
//
// The same program comes in two sizes. One has Python, phlo, its packages, the SQL engine,
// PostgreSQL and Observatory packed at its end and needs no internet. The other is small and
// downloads that pack the first time. Both unpack it once into a folder that every project
// shares, and give each project an environment of its own made of hard links, as uv does.
//
// Every command goes to the phlo in the project, or outside one to the phlo in the pack. Only
// two do more: phlo init gives the new project its environment and puts uv in place, and
// phlo self update replaces this program.
package main

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"syscall"
)

func main() {
	code, err := command(os.Args[1:])
	if err != nil {
		say("phlo: " + err.Error())
		code = 1
	}
	os.Exit(code)
}

func command(args []string) (int, error) {
	if len(args) > 0 && args[0] == "init" {
		return initProject(args)
	}
	if len(args) > 0 && args[0] == "self" {
		return update(args[1:])
	}
	root, err := project()
	if err != nil {
		return 1, err
	}
	if root == "" {
		store, err := ready()
		if err != nil {
			return 1, err
		}
		return 1, become(packedPhlo(store, args), []string{"PYTHONPATH=" + store + "/site"})
	}
	// Its own Python is a link to the shared folder.
	if _, err := os.Stat(root + "/.venv/bin/python"); err != nil {
		if err := prepare(root); err != nil {
			return 1, err
		}
	}
	if !exists(root + "/.venv/bin/phlo") {
		return 1, errors.New("this project's .venv has no phlo in it. Delete the folder .venv and run this again.")
	}
	if err := settle(root); err != nil {
		return 1, err
	}
	if followsReleases(args) {
		return upgradeFromHere(root, args)
	}
	env, err := environment(root)
	if err != nil {
		return 1, err
	}
	return 1, become(append([]string{root + "/.venv/bin/phlo"}, args...), env)
}

// followsReleases says whether these arguments move a project from a phlo on GitHub to the
// released ones, which the phlo in that project can be too old for.
func followsReleases(args []string) bool {
	at := slices.IndexFunc(args, func(a string) bool { return !strings.HasPrefix(a, "-") })
	return at >= 0 && args[at] == "upgrade" && slices.Contains(args, "--released")
}

// upgradeFromHere upgrades a project with the phlo of the pack.
func upgradeFromHere(root string, args []string) (int, error) {
	store, err := ready()
	if err != nil {
		return 1, err
	}
	env, err := environment(root)
	if err != nil {
		return 1, err
	}
	return 1, become(packedPhlo(store, args), append(env, "PYTHONPATH="+store+"/site", "PHLO_OUTSIDE_PROJECT=1"))
}

// packedPhlo is the phlo of the pack, which needs no project.
func packedPhlo(store string, args []string) []string {
	return append([]string{store + "/python/bin/python3", "-c", "import sys; sys.argv[0] = 'phlo'; from phlo.cli.main import main; main()"}, args...)
}

// run runs a program with this terminal and returns its exit code.
func run(argv []string, dir string, add []string, quiet bool) (int, error) {
	c := exec.Command(argv[0], argv[1:]...)
	c.Dir, c.Env = dir, append(os.Environ(), add...)
	c.Stdin, c.Stderr = os.Stdin, os.Stderr
	if !quiet {
		c.Stdout = os.Stdout
	}
	err := c.Run()
	if exit, ok := errors.AsType[*exec.ExitError](err); ok {
		if status := exit.Sys().(syscall.WaitStatus); status.Signaled() {
			return 128 + int(status.Signal()), nil
		}
		return exit.ExitCode(), nil
	}
	return 0, err
}

// become turns this process into another program, so that Ctrl-C and the exit code are its own.
func become(argv, add []string) error {
	c := exec.Cmd{Env: append(os.Environ(), add...)}
	return fmt.Errorf("cannot run %s: %w", argv[0], syscall.Exec(argv[0], argv, c.Environ()))
}

func here() (string, error) {
	dir, err := os.Getwd()
	if err != nil {
		return "", err
	}
	return filepath.EvalSymlinks(dir)
}

// project is the one that this folder is in, if any.
func project() (string, error) {
	dir, err := here()
	if err != nil {
		return "", err
	}
	for {
		if exists(dir + "/phlo.yaml") {
			return dir, nil
		}
		if up := filepath.Dir(dir); up != dir {
			dir = up
		} else {
			return "", nil
		}
	}
}

// prepare makes the environment of a project that has none, or whose Python is gone.
func prepare(root string) error {
	store, err := ready()
	if err != nil {
		return err
	}
	ours, err := isOurs(root)
	if err != nil {
		return err
	}
	if ours {
		if err := makeVenv(store, root); err != nil {
			return err
		}
		if more, err := hasOwnPackages(store, root); err != nil || !more {
			return err
		}
	}
	if why, err := otherPhlo(store, root); err != nil {
		return err
	} else if why != "" {
		say(why)
	}
	say("Adding the project's own packages with uv")
	env, err := environment(root)
	if err != nil {
		return err
	}
	if code, err := run([]string{store + "/bin/uv", "sync", "--inexact"}, root, env, false); err != nil || code != 0 {
		return errors.New("uv could not add the project's own packages")
	}
	return nil
}

// environment is for phlo to install packages with uv: the person's own, or else the one in the pack.
func environment(root string) ([]string, error) {
	search, ok := os.LookupEnv("PATH")
	if !ok {
		search = "/usr/bin:/bin"
	}
	store, err := place()
	return []string{"PATH=" + root + "/.venv/bin:" + search + ":" + store + "/bin", "VIRTUAL_ENV=" + root + "/.venv"}, err
}

// initProject is phlo init, and then what it leaves to uv.
func initProject(args []string) (int, error) {
	dir, err := here()
	if err != nil {
		return 1, err
	}
	at := func(name string) string {
		if strings.HasPrefix(name, "/") {
			return name
		}
		return dir + "/" + name
	}
	// A folder that an argument names and that is no project yet is the one to be made.
	var fresh []string
	for _, a := range args[1:] {
		if !strings.HasPrefix(a, "-") && !exists(at(a)+"/phlo.yaml") {
			fresh = append(fresh, a)
		}
	}
	store, err := ready()
	if err != nil {
		return 1, err
	}
	quiet := len(fresh) > 0 && !slices.ContainsFunc(args, func(a string) bool { return a == "--json" || a == "--help" || a == "-h" })
	if quiet {
		say("Making the project")
	}
	code, err := run(packedPhlo(store, args), dir, []string{"PYTHONPATH=" + store + "/site"}, quiet)
	if code != 0 || err != nil {
		return code, err
	}
	for _, name := range fresh {
		root := at(name)
		if !exists(root + "/phlo.yaml") {
			continue
		}
		ours, err := isOurs(root)
		if err != nil {
			return 1, err
		}
		if ours {
			if err := adopt(store, root); err != nil {
				return 1, err
			}
		}
		if err := prepare(root); err != nil {
			return 1, err
		}
		uv, err := giveUV(store)
		if err != nil {
			return 1, err
		}
		if quiet {
			fmt.Printf("Made %[1]s. To open it:\n\n  cd %[1]s\n  %[2]s services add observatory\n\nTo add a package: %[2]s packages install NAME\n%[3]s", name, myName(), uv)
		}
	}
	return 0, nil
}

// myName is how to call this program. Another phlo can come first on PATH, such as one that uv installed.
func myName() string {
	me, err := os.Executable()
	if err != nil {
		return "phlo"
	}
	first, err := filepath.EvalSymlinks(firstOnPath("phlo"))
	if self, other := filepath.EvalSymlinks(me); err == nil && other == nil && first == self {
		return "phlo"
	}
	return me
}

func firstOnPath(name string) string {
	for dir := range strings.SplitSeq(os.Getenv("PATH"), ":") {
		if dir != "" && exists(dir+"/"+name) {
			return dir + "/" + name
		}
	}
	return ""
}

// giveUV puts uv where its own installer does, unless there is one, and returns what to say about it.
func giveUV(store string) (string, error) {
	if firstOnPath("uv") != "" {
		return "", nil
	}
	user := os.Getenv("HOME")
	if user == "" {
		return "", errors.New("HOME is not set")
	}
	dir := user + "/.local/bin"
	if exists(dir + "/uv") {
		return "", nil
	}
	if err := os.MkdirAll(dir, 0o777); err != nil {
		return "", err
	}
	for _, name := range []string{"uv", "uvx"} {
		if !exists(dir + "/" + name) {
			if err := copyFile(store+"/bin/"+name, dir+"/"+name); err != nil {
				return "", err
			}
		}
	}
	return "\nphlo has also put uv in " + dir + ", for when you want it yourself.\n", nil
}
