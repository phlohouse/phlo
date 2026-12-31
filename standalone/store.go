package main

import (
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"time"
)

const (
	remoteMagic = "PHLOGETS"
	// In each version, the projects whose environment was made from it, one on a line.
	projects = "projects.txt"
)

// source says where the packed files are: at the end of this program, or at an address.
type source struct {
	program      string
	small        bool
	url, sha, id string
	size         int
	newest       string
	pack         *Pack
}

func sourceOf(program string) (*source, error) {
	tail, _, err := ending(program, tailSize)
	if err != nil {
		return nil, err
	}
	if isPack(tail) {
		p, err := openPack(program)
		if err != nil {
			return nil, err
		}
		return &source{program: program, id: p.id, newest: p.program, pack: p}, nil
	}
	n := len(tail)
	if n < 16 || string(tail[n-8:]) != remoteMagic {
		return nil, errors.New("this program was built without its packed files")
	}
	size := binary.LittleEndian.Uint64(tail[n-16:])
	if size > largestList {
		return nil, errors.New("this program is damaged")
	}
	all, _, err := ending(program, int(size)+16)
	if err != nil {
		return nil, err
	}
	f := strings.Split(strings.TrimSpace(string(all[:len(all)-16])), "\n")
	if len(f) != 5 {
		return nil, errors.New("this program is damaged")
	}
	length, err := strconv.Atoi(f[3])
	if err != nil {
		return nil, errors.New("this program is damaged")
	}
	return &source{program: program, small: true, url: f[0], sha: f[1], id: f[2], size: length, newest: f[4]}, nil
}

func own() (*source, error) {
	me, err := os.Executable()
	if err != nil {
		return nil, err
	}
	return sourceOf(me)
}

func home() (string, error) {
	if data := os.Getenv("XDG_DATA_HOME"); data != "" {
		return filepath.Join(data, "phlo"), nil
	}
	if user := os.Getenv("HOME"); user != "" {
		return filepath.Join(user, ".local/share/phlo"), nil
	}
	return "", errors.New("HOME is not set")
}

// words are the lines of a small file in the store.
func words(name string) ([]string, error) {
	b, err := os.ReadFile(name)
	return strings.Split(strings.TrimSpace(string(b)), "\n"), err
}

func exists(name string) bool {
	_, err := os.Lstat(name)
	return err == nil
}

// place is where the unpacked files are, or will be.
func place() (string, error) {
	s, err := own()
	if err != nil {
		return "", err
	}
	all, err := home()
	return filepath.Join(all, s.id), err
}

// ready is the folder of the unpacked files, after downloading and unpacking them the first time.
func ready() (string, error) {
	s, err := own()
	if err != nil {
		return "", err
	}
	all, err := home()
	if err != nil {
		return "", err
	}
	dir := filepath.Join(all, s.id)
	if exists(dir) {
		return dir, nil
	}
	if !s.small {
		return dir, unpackTo(s.program, s.pack, dir)
	}
	if err := os.MkdirAll(all, 0o777); err != nil {
		return "", err
	}
	name := dir + ".pack"
	if err := download(s.url, s.sha, s.size, name); err != nil {
		return "", err
	}
	defer os.Remove(name)
	p, err := openPack(name)
	if err != nil {
		return "", err
	}
	return dir, unpackTo(name, p, dir)
}

// versions are the folders of all unpacked versions.
func versions() ([]string, error) {
	all, err := home()
	if err != nil {
		return nil, err
	}
	// One without the list is still being unpacked, or was left half done.
	lists, err := filepath.Glob(filepath.Join(all, "*", "files.txt"))
	for i, list := range lists {
		lists[i] = filepath.Dir(list)
	}
	return lists, err
}

// latest is the version that was unpacked last, or nothing.
func latest() (string, error) {
	all, err := versions()
	best, when := "", time.Time{}
	for _, dir := range all {
		info, err := os.Stat(filepath.Join(dir, "files.txt"))
		if err != nil {
			return "", err
		}
		if info.ModTime().After(when) {
			best, when = dir, info.ModTime()
		}
	}
	return best, err
}

// note notes that the project in root uses the version in store.
func note(store, root string) error {
	list := filepath.Join(store, projects)
	if have, err := words(list); err == nil && slices.Contains(have, root) {
		return nil
	}
	f, err := os.OpenFile(list, os.O_WRONLY|os.O_CREATE|os.O_APPEND, 0o666)
	if err != nil {
		return err
	}
	defer f.Close()
	_, err = f.WriteString(root + "\n")
	return err
}

// tidy removes the versions that no project uses, except the one called keep, and returns how
// many. If a project was moved or not found, it gets a new environment at its next command.
func tidy(keep string) (int, error) {
	all, err := versions()
	if err != nil {
		return 0, err
	}
	gone := 0
	for _, dir := range all {
		roots, err := words(filepath.Join(dir, projects))
		// The first builds kept no list, so nobody knows who uses those.
		if filepath.Base(dir) == keep || err != nil {
			continue
		}
		if slices.ContainsFunc(roots, func(root string) bool { return root != "" && uses(root, dir) }) {
			continue
		}
		if err := os.RemoveAll(dir); err != nil {
			return gone, err
		}
		gone++
	}
	return gone, nil
}

func uses(root, dir string) bool {
	python, err := os.Readlink(filepath.Join(root, ".venv/bin/python"))
	return err == nil && strings.HasPrefix(python, dir+"/")
}

// unpackTo unpacks next to dir and renames, so that a half unpacked folder is never used.
func unpackTo(from string, p *Pack, dir string) (err error) {
	fresh := fmt.Sprintf("%s.%d", dir, os.Getpid())
	if err := os.MkdirAll(fresh, 0o777); err != nil {
		return err
	}
	defer func() {
		if err != nil {
			os.RemoveAll(fresh)
		}
	}()
	old, err := latest()
	if err != nil {
		return err
	}
	if err := p.unpack(from, fresh, old); err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(fresh, "files.txt"), []byte(p.text), 0o666); err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(fresh, projects), nil, 0o666); err != nil {
		return err
	}
	if err := warm(fresh, old); err != nil {
		return err
	}
	if err := os.Rename(fresh, dir); err != nil {
		if !exists(filepath.Join(dir, "files.txt")) {
			return err
		}
		// Another phlo was quicker.
		return os.RemoveAll(fresh)
	}
	return nil
}

// warm gets the unpacked files ready to run. Without this phlo works too, but the first one is slow.
func warm(dir, old string) error {
	c := exec.Command(filepath.Join(dir, "python/bin/python3"), "-I", filepath.Join(dir, "warm.py"), dir, old)
	c.Stderr = os.Stderr
	out, err := c.StdoutPipe()
	if err != nil {
		return err
	}
	if err := c.Start(); err != nil {
		return err
	}
	bar := startBar("Getting it ready", 100)
	dots := make([]byte, 256)
	for {
		n, err := out.Read(dots)
		bar.Add(n)
		if err != nil {
			break
		}
	}
	bar.Finish()
	if c.Wait() != nil {
		return errors.New("phlo's own Python does not run here")
	}
	return nil
}

// download downloads with the system's curl, and keeps the file only when its SHA-256 is right.
// When the connection breaks, what came so far stays, and the next try goes on from there.
func download(url, sha string, size int, to string) error {
	part := to + ".part"
	begun := exists(part)
	status, err := curl("Downloading phlo", url, part, size)
	if err != nil {
		return err
	}
	// 22, 33 and 36: the server would not go on from there, so start again.
	if status == 22 || status == 33 || status == 36 {
		os.Remove(part)
		if begun {
			if status, err = curl("Downloading phlo", url, part, size); err != nil {
				return err
			}
		}
	}
	if status != 0 {
		return fmt.Errorf("cannot download phlo from %s", url)
	}
	have, err := checksum(part)
	if err != nil {
		return err
	}
	if have != sha {
		os.Remove(part)
		return errors.New("the download of phlo is not the file that was expected, so it was deleted")
	}
	return os.Rename(part, to)
}

// curl runs curl and returns its exit code, and shows how much of the file is there meanwhile.
func curl(what, url, part string, size int) (int, error) {
	c := exec.Command("curl", "--fail", "--location", "--silent", "--show-error", "--retry", "3", "--continue-at", "-", "--output", part, url)
	c.Stderr = os.Stderr
	if c.Start() != nil {
		return 1, errors.New("curl is needed to download phlo")
	}
	bar := startBar(what, size)
	ended := make(chan error, 1)
	go func() { ended <- c.Wait() }()
	had := 0
	for running := true; running; {
		select {
		case <-ended:
			running = false
		case <-time.After(100 * time.Millisecond):
		}
		if info, err := os.Stat(part); err == nil && int(info.Size()) > had {
			bar.Add(int(info.Size()) - had)
			had = int(info.Size())
		}
	}
	bar.Finish()
	return c.ProcessState.ExitCode(), nil
}

func checksum(name string) (string, error) {
	f, err := os.Open(name)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	_, err = io.CopyBuffer(h, struct{ io.Reader }{f}, make([]byte, 1<<20))
	return hex.EncodeToString(h.Sum(nil)), err
}
