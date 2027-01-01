package main

import (
	"errors"
	"fmt"
	"os"
	"path"
	"path/filepath"
	"strings"
	"unicode/utf8"
)

// No console script comes near this size.
const largestScript = 65536

// makeVenv makes a project's own environment. Its packages are hard links to the shared folder,
// so it takes no space and no time, and uv can add to it or take away from it like any other.
func makeVenv(store, root string) error {
	damaged := fmt.Errorf("%s is damaged. Delete that folder and try again.", store)
	text, err := os.ReadFile(filepath.Join(store, "files.txt"))
	if err != nil {
		return damaged
	}
	p, err := readPack(string(text), 0)
	if err != nil {
		return damaged
	}
	v, err := words(filepath.Join(store, "python.txt"))
	if err != nil {
		return err
	}
	version, python, env := v[0], store+"/python/bin/python3", root+"/.venv"
	minor := strings.Join(strings.SplitN(version, ".", 3)[:2], ".")
	packages := env + "/lib/python" + minor + "/site-packages"
	for _, dir := range []string{env + "/bin", packages} {
		if err := os.MkdirAll(dir, 0o777); err != nil {
			return err
		}
	}
	settings := fmt.Sprintf("home = %s/python/bin\nimplementation = CPython\nversion_info = %s\ninclude-system-site-packages = false\n", store, version)
	if err := os.WriteFile(env+"/pyvenv.cfg", []byte(settings), 0o666); err != nil {
		return err
	}
	if err := os.WriteFile(env+"/.gitignore", []byte("*"), 0o666); err != nil {
		return err
	}
	tag := "cpython-" + strings.ReplaceAll(minor, ".", "")
	made, inProject := folders{}, folders{}
	var pairs [][2]string
	for _, c := range p.chunks {
		for _, f := range c.files {
			if name, ok := strings.CutPrefix(f.path, "site/"); ok {
				if err := made.add(packages, name); err != nil {
					return err
				}
				pairs = append(pairs, [2]string{store + "/" + f.path, packages + "/" + name})
				if !strings.HasSuffix(name, ".py") {
					continue
				}
				ready := compiled(name, tag)
				if exists(store + "/site/" + ready) {
					if err := made.add(packages, ready); err != nil {
						return err
					}
					pairs = append(pairs, [2]string{store + "/site/" + ready, packages + "/" + ready})
				}
			} else if name, ok := strings.CutPrefix(f.path, "project/"); ok {
				if err := inProject.add(root+"/.phlo", name); err != nil {
					return err
				}
				pairs = append(pairs, [2]string{store + "/" + f.path, root + "/.phlo/" + name})
			} else if name, ok := strings.CutPrefix(f.path, "programs/"); ok {
				pairs = append(pairs, [2]string{store + "/" + f.path, env + "/bin/" + name})
			}
		}
	}
	const tasks = 4
	err = together(tasks, tasks, func(i int) error {
		for ; i < len(pairs); i += tasks {
			if err := hardLink(pairs[i][0], pairs[i][1]); err != nil {
				return err
			}
		}
		return nil
	})
	if err != nil {
		return err
	}
	for _, l := range p.links {
		if name, ok := strings.CutPrefix(l.path, "site/"); ok {
			if err := made.add(packages, name); err != nil {
				return err
			}
			if err := symlink(l.target, packages+"/"+name); err != nil {
				return err
			}
		}
	}
	scripts, err := words(store + "/scripts.txt")
	if err != nil {
		return err
	}
	for _, line := range scripts {
		f := strings.Split(line, " ")
		first, _, _ := strings.Cut(f[2], ".")
		// Its first line cannot name a program with a long path, so a shell starts it.
		text := fmt.Sprintf("#!/bin/sh\n'''exec' '%s/bin/python' \"$0\" \"$@\"\n' '''\nimport sys\nfrom %s import %s\nif __name__ == \"__main__\":\n    sys.exit(%s())\n", env, f[1], first, f[2])
		if err := create(env+"/bin/"+f[0], []byte(text), 0o755, os.O_TRUNC); err != nil {
			return err
		}
	}
	if err := activation(p, store, env); err != nil {
		return err
	}
	if err := note(store, root); err != nil {
		return err
	}
	// Last: a project with a python in it is finished.
	for _, name := range []string{"python3", "python" + minor, "python"} {
		if err := symlink(python, env+"/bin/"+name); err != nil {
			return err
		}
	}
	return nil
}

// activation writes what a shell reads to put the programs of the environment first, which uv
// made for each shell.
func activation(p *Pack, store, env string) error {
	for _, c := range p.chunks {
		for _, f := range c.files {
			name, ok := strings.CutPrefix(f.path, "activate/")
			if !ok {
				continue
			}
			b, err := os.ReadFile(store + "/" + f.path)
			if err != nil {
				return err
			}
			text := strings.ReplaceAll(string(b), "@VENV@", env)
			if err := create(env+"/bin/"+name, []byte(text), 0o644, os.O_TRUNC); err != nil {
				return err
			}
		}
	}
	return nil
}

// compiled is where Python keeps what it compiled from the file at name.
func compiled(name, tag string) string {
	dir, base := path.Split(name)
	return dir + "__pycache__/" + strings.TrimSuffix(base, ".py") + "." + tag + ".pyc"
}

// settle gives programs in a .venv the path of now. They name its Python by the whole path, so
// they break when the project's folder moves, and a copy of the folder would run the first one's.
func settle(root string) error {
	env := root + "/.venv"
	bin := env + "/bin"
	b, err := os.ReadFile(bin + "/phlo")
	if err != nil {
		return err
	}
	was := placeIn(string(b))
	if was == "" || was == root {
		return nil
	}
	entries, err := os.ReadDir(bin)
	if err != nil {
		return err
	}
	for _, e := range entries {
		name := bin + "/" + e.Name()
		info, err := e.Info()
		if err != nil {
			return err
		}
		if !e.Type().IsRegular() || info.Size() > largestScript {
			continue
		}
		b, err := os.ReadFile(name)
		if err != nil {
			return err
		}
		if !utf8.Valid(b) || !strings.Contains(string(b), was+"/.venv") {
			continue
		}
		// In one step, so that a half written program is never run.
		text := strings.ReplaceAll(string(b), was+"/.venv", env)
		if err := create(name+".new", []byte(text), info.Mode().Perm(), os.O_TRUNC); err != nil {
			return err
		}
		if err := os.Rename(name+".new", name); err != nil {
			return err
		}
	}
	// Whoever tidies up old versions looks for the project where it is.
	python, err := os.Readlink(bin + "/python")
	if err != nil {
		return nil
	}
	if store, _, ok := strings.Cut(python, "/python/bin/"); ok && exists(store+"/files.txt") {
		return note(store, root)
	}
	return nil
}

// placeIn is the folder of the project whose Python this script names, or nothing.
func placeIn(script string) string {
	before, _, ok := strings.Cut(script, "/.venv/bin/python")
	if !ok {
		return ""
	}
	return before[strings.LastIndexAny(before, "'!")+1:]
}

// hardLink makes hard links, or copies when the project is on another disk.
func hardLink(from, to string) error {
	err := os.Link(from, to)
	if err == nil || errors.Is(err, os.ErrExist) {
		return nil
	}
	return copyFile(from, to)
}

func copyFile(from, to string) error {
	info, err := os.Stat(from)
	if err != nil {
		return err
	}
	b, err := os.ReadFile(from)
	if err != nil {
		return err
	}
	return create(to, b, info.Mode().Perm(), os.O_TRUNC)
}

// symlink makes a symbolic link in place of any that was there, such as one to a folder that is gone.
func symlink(target, at string) error {
	err := os.Symlink(target, at)
	if !errors.Is(err, os.ErrExist) {
		return err
	}
	if err := os.Remove(at); err != nil {
		return err
	}
	return os.Symlink(target, at)
}

// adopt gives a new project the lock and the packages that the pack was made with.
func adopt(store, root string) error {
	b, err := os.ReadFile(root + "/pyproject.toml")
	if err != nil {
		return err
	}
	text := strings.TrimSuffix(string(b), "\n")
	more, err := words(store + "/requires.txt")
	if err != nil {
		return err
	}
	var out strings.Builder
	for line := range strings.SplitSeq(text, "\n") {
		out.WriteString(line + "\n")
		if strings.HasPrefix(line, "    \"phlo[") {
			for _, m := range more {
				out.WriteString("    \"" + m + "\",\n")
			}
		}
	}
	sources, err := os.ReadFile(store + "/sources.txt")
	if err != nil {
		return err
	}
	out.WriteString("\n" + string(sources) + "\n")
	if err := os.WriteFile(root+"/pyproject.toml", []byte(out.String()), 0o666); err != nil {
		return err
	}
	lock, err := lockFor(store, text)
	if err != nil {
		return err
	}
	return os.WriteFile(root+"/uv.lock", []byte(lock), 0o666)
}

// isOurs says whether the project is a puddle, which the pack has most or all packages of.
func isOurs(root string) (bool, error) {
	b, err := os.ReadFile(root + "/pyproject.toml")
	return strings.Contains(string(b), `"phlo[puddle,`), err
}

// hasOwnPackages says whether the project asks for more than the pack has, which is a puddle as
// phlo init makes it when nothing else is chosen.
func hasOwnPackages(store, root string) (bool, error) {
	b, err := os.ReadFile(root + "/pyproject.toml")
	if err != nil {
		return false, err
	}
	have, err := os.ReadFile(root + "/uv.lock")
	if err != nil || !strings.Contains(string(b), `"phlo[puddle,dbos,transform]`) {
		return true, nil
	}
	lock, err := lockFor(store, string(b))
	return string(have) != lock, err
}

func lockFor(store, pyproject string) (string, error) {
	for line := range strings.SplitSeq(pyproject, "\n") {
		if strings.HasPrefix(line, `name = "`) {
			b, err := os.ReadFile(store + "/uv.lock")
			return strings.ReplaceAll(string(b), `name = "phlo-project"`, line), err
		}
	}
	return "", errors.New("pyproject.toml has no name")
}

// otherPhlo is what to say when uv.lock has another phlo than the pack, which uv then installs.
func otherPhlo(store, root string) (string, error) {
	lock, err := os.ReadFile(root + "/uv.lock")
	if errors.Is(err, os.ErrNotExist) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	own, err := os.ReadFile(store + "/uv.lock")
	if err != nil {
		return "", err
	}
	here, _ := phloIn(string(own))
	version, commit := phloIn(string(lock))
	switch {
	case commit != "":
		return fmt.Sprintf("This project takes phlo from GitHub (%s, commit %.7s), so it gets that one and not the released %s.\nTo move it to the releases: %s upgrade plan --released", version, commit, here, myName()), nil
	case version != "" && version != here:
		return fmt.Sprintf("This project's uv.lock has phlo %s, so it gets that one and not %s.\nTo see what is newer: %s upgrade plan", version, here, myName()), nil
	}
	return "", nil
}

// phloIn is the version of phlo in a lock file, and its commit when it comes from Git.
func phloIn(lock string) (version, commit string) {
	_, rest, ok := strings.Cut(strings.ReplaceAll(lock, "\r\n", "\n"), "[[package]]\nname = \"phlo\"\n")
	if !ok {
		return "", ""
	}
	entry, _, _ := strings.Cut(rest, "[[package]]")
	for line := range strings.SplitSeq(entry, "\n") {
		if v, ok := strings.CutPrefix(line, `version = "`); ok {
			version = strings.TrimSuffix(v, `"`)
		}
		if from, ok := strings.CutPrefix(line, `source = { git = "`); ok {
			_, commit, _ = strings.Cut(from, "#")
			commit, _, _ = strings.Cut(commit, `"`)
		}
	}
	return version, commit
}
