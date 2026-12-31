package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"fmt"
	"os"
	"path"
	"path/filepath"
	"strconv"
	"strings"

	"sync"
)

const (
	packMagic   = "PHLOPACK"
	tailSize    = 64
	largestList = 64 << 20
	// How many bytes of work it is in the progress bar to make a file, however small.
	eachFile = 65536
)

type chunk struct {
	at, packed, size int
	x86              bool
	sha              string
	files            []file
}

type file struct {
	path     string
	mode     os.FileMode
	at, size int
}

type link struct{ path, target string }

// Pack is the list of what is in the packed files. They sit at the end of the program itself, or
// in a file that the small program downloads:
//
//	chunk chunk .. list | list size, list packed size, whole size (8 bytes each) | SHA-256 of the list | PHLOPACK
type Pack struct {
	id string
	// Where the newest program is.
	program string
	text    string
	chunks  []chunk
	links   []link
}

// ending is the last n bytes of a file, or fewer when it is smaller.
func ending(name string, n int) ([]byte, int, error) {
	f, err := os.Open(name)
	if err != nil {
		return nil, 0, err
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil {
		return nil, 0, err
	}
	size := int(info.Size())
	b := make([]byte, min(n, size))
	_, err = f.ReadAt(b, int64(size-len(b)))
	return b, size, err
}

func isPack(tail []byte) bool { return len(tail) == tailSize && string(tail[56:]) == packMagic }

// part reads packed bytes, with the spare ones that unpacking needs.
func part(name string, at, n int) ([]byte, error) {
	f, err := os.Open(name)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	b := make([]byte, n+spare)
	_, err = f.ReadAt(b[:n], int64(at))
	return b, err
}

var errList = fmt.Errorf("the list of packed files is damaged")

func openPack(name string) (*Pack, error) {
	tail, all, err := ending(name, tailSize)
	if err != nil {
		return nil, err
	}
	if !isPack(tail) {
		return nil, fmt.Errorf("%s has no packed files at its end", name)
	}
	size := binary.LittleEndian.Uint64(tail)
	packed := binary.LittleEndian.Uint64(tail[8:])
	whole := binary.LittleEndian.Uint64(tail[16:])
	end := uint64(all - tailSize)
	if packed > whole || whole > end || size > largestList {
		return nil, errList
	}
	data, err := part(name, int(end-packed), int(packed))
	if err != nil {
		return nil, err
	}
	text, err := unlzma(data, int(size), func(int) {})
	if err != nil {
		return nil, errList
	}
	if sum := sha256.Sum256(text); !bytes.Equal(sum[:], tail[24:56]) {
		return nil, errList
	}
	return readPack(string(text), int(end-whole))
}

// readPack parses the list. The chunks start at base.
func readPack(text string, base int) (*Pack, error) {
	p := &Pack{text: text}
	for line := range strings.Lines(text) {
		f := strings.Split(strings.TrimSuffix(line, "\n"), "\t")
		numbers := func(from, to int) (n [3]int, err error) {
			for i, s := range f[from:to] {
				if n[i], err = strconv.Atoi(s); err != nil {
					return n, errList
				}
			}
			return n, nil
		}
		switch {
		case f[0] == "id" && len(f) == 2:
			p.id = f[1]
		case f[0] == "program" && len(f) == 2:
			p.program = f[1]
		case f[0] == "chunk" && len(f) == 6:
			n, err := numbers(1, 4)
			if err != nil {
				return nil, err
			}
			p.chunks = append(p.chunks, chunk{at: base + n[0], packed: n[1], size: n[2], x86: f[4] == "x86", sha: f[5]})
		case f[0] == "file" && len(f) == 5 && len(p.chunks) > 0:
			n, err := numbers(1, 4)
			if err != nil {
				return nil, err
			}
			c := &p.chunks[len(p.chunks)-1]
			c.files = append(c.files, file{mode: os.FileMode(n[0]), at: n[1], size: n[2], path: f[4]})
		case f[0] == "link" && len(f) == 3:
			p.links = append(p.links, link{target: f[1], path: f[2]})
		case f[0] != "":
			return nil, errList
		}
	}
	return p, nil
}

func unpackChunk(from string, c chunk, to, old string, bar *Bar) error {
	raw, err := part(from, c.at, c.packed)
	if err != nil {
		return err
	}
	data, err := unlzma(raw, c.size, bar.Add)
	if err != nil {
		return fmt.Errorf("a part of the packed files is damaged")
	}
	if c.x86 {
		unfilterX86(data)
	}
	if sum := sha256.Sum256(data); hex.EncodeToString(sum[:]) != c.sha {
		return fmt.Errorf("a part of the packed files is damaged")
	}
	for _, f := range c.files {
		b := data[f.at : f.at+f.size]
		if old == "" || !shared(filepath.Join(old, f.path), filepath.Join(to, f.path), f.mode, b) {
			if err := create(filepath.Join(to, f.path), b, f.mode, os.O_EXCL); err != nil {
				return err
			}
		}
		bar.Add(f.size + eachFile)
	}
	return nil
}

// create writes a file with exactly this mode.
func create(name string, b []byte, mode os.FileMode, how int) error {
	f, err := os.OpenFile(name, os.O_WRONLY|os.O_CREATE|how, mode)
	if err != nil {
		return err
	}
	if _, err := f.Write(b); err != nil {
		f.Close()
		return err
	}
	return f.Close()
}

// shared makes a hard link to a file of an older version if it has the same bytes, and says
// whether it did.
func shared(from, to string, mode os.FileMode, b []byte) bool {
	info, err := os.Lstat(from)
	if err != nil || !info.Mode().IsRegular() || info.Size() != int64(len(b)) || info.Mode().Perm() != mode {
		return false
	}
	have, err := os.ReadFile(from)
	return err == nil && bytes.Equal(have, b) && os.Link(from, to) == nil
}

// unpack unpacks everything into the empty folder to, several chunks at a time. What the older
// version in the folder old has too takes no more space; old is empty if there is none.
func (p *Pack) unpack(from, to, old string) error {
	made := folders{}
	size := 0
	for _, c := range p.chunks {
		// Each byte counts twice: once unpacked, and once in its file.
		size += 2*c.size + eachFile*len(c.files)
		for _, f := range c.files {
			if err := made.add(to, f.path); err != nil {
				return err
			}
		}
	}
	for _, l := range p.links {
		if err := made.add(to, l.path); err != nil {
			return err
		}
	}
	bar := startBar("Unpacking", size)
	err := together(len(p.chunks), 4, func(i int) error { return unpackChunk(from, p.chunks[i], to, old, bar) })
	bar.Finish()
	if err != nil {
		return err
	}
	for _, l := range p.links {
		if err := os.Symlink(l.target, filepath.Join(to, l.path)); err != nil {
			return err
		}
	}
	return nil
}

// folders are the ones that were made already.
type folders map[string]bool

// add makes the folder that holds name, once.
func (made folders) add(to, name string) error {
	dir := path.Dir(name)
	if made[dir] {
		return nil
	}
	made[dir] = true
	return os.MkdirAll(filepath.Join(to, dir), 0o777)
}

// together does n things, so many at a time, and returns the first error.
func together(n, atOnce int, do func(int) error) error {
	var wait sync.WaitGroup
	errs := make([]error, n)
	next := make(chan int)
	for range atOnce {
		wait.Go(func() {
			for i := range next {
				errs[i] = do(i)
			}
		})
	}
	for i := range n {
		next <- i
	}
	close(next)
	wait.Wait()
	for _, err := range errs {
		if err != nil {
			return err
		}
	}
	return nil
}
