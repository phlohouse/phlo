package main

import (
	"errors"
	"math/bits"
)

// LZMA, and the filter that makes x86 programs pack better. Go's own library has neither.

var errCorrupt = errors.New("corrupt")

// Where each group of probabilities starts in one table.
const (
	isMatch    = 0
	isRep      = 192
	isRep0     = 204
	isRep1     = 216
	isRep2     = 228
	isRep0Long = 240
	slotAt     = 432
	special    = 688
	align      = 816
	lenAt      = 832
	repLen     = 1360
	literal    = 1888
	probs      = 8032

	// Spare bytes that the input needs after its end. One step reads fewer than this.
	spare = 96
	step  = 2 << 20
)

type decoder struct {
	width, code uint32
	at          int
	src         []byte
	p           [1 << 13]uint16
}

func (d *decoder) bit(i int) int {
	width, code := d.width, d.code
	if width < 1<<24 {
		width <<= 8
		code = code<<8 | uint32(d.src[d.at])
		d.at++
	}
	slot := &d.p[i&(1<<13-1)]
	prob := uint32(*slot)
	bound := width >> 11 * prob
	if code < bound {
		d.width, d.code = bound, code
		*slot = uint16(prob + (2048-prob)>>5)
		return 0
	}
	d.width, d.code = width-bound, code-bound
	*slot = uint16(prob - prob>>5)
	return 1
}

// tree reads bits, highest first, from m until it reaches limit.
func (d *decoder) tree(base, m, limit int) int {
	width, code, at, src := d.width, d.code, d.at, d.src
	for m < limit {
		if width < 1<<24 {
			width <<= 8
			code = code<<8 | uint32(src[at])
			at++
		}
		slot := &d.p[(base+m)&(1<<13-1)]
		prob := uint32(*slot)
		bound := width >> 11 * prob
		m <<= 1
		if code < bound {
			width = bound
			*slot = uint16(prob + (2048-prob)>>5)
		} else {
			width -= bound
			code -= bound
			*slot = uint16(prob - prob>>5)
			m |= 1
		}
	}
	d.width, d.code, d.at = width, code, at
	return m
}

func (d *decoder) treeLow(base, n int) int {
	m, v := 1, 0
	for i := range n {
		b := d.bit(base + m)
		m = m<<1 | b
		v |= b << i
	}
	return v
}

func (d *decoder) direct(n int) int {
	v := 0
	for range n {
		if d.width < 1<<24 {
			d.width <<= 8
			d.code = d.code<<8 | uint32(d.src[d.at])
			d.at++
		}
		d.width >>= 1
		_, less := bits.Sub32(d.code, d.width, 0)
		d.code -= d.width & (less - 1)
		v = v<<1 | int(1-less)
	}
	return v
}

func (d *decoder) length(base, pos int) int {
	if d.bit(base) == 0 {
		return 2 + d.tree(base+16+pos<<3, 1, 8) - 8
	}
	if d.bit(base+1) == 0 {
		return 10 + d.tree(base+144+pos<<3, 1, 8) - 8
	}
	return 18 + d.tree(base+272, 1, 256) - 256
}

// unlzma unpacks a raw LZMA stream (lc 3, lp 0, pb 2) of exactly size bytes. src ends with
// spare other bytes. It tells tick now and then how many more bytes are done.
func unlzma(src []byte, size int, tick func(int)) ([]byte, error) {
	if len(src) < 5+spare {
		return nil, errCorrupt
	}
	out := make([]byte, size)
	last := len(src) - spare
	d := &decoder{width: 1<<32 - 1, at: 5, src: src}
	for i := range d.p {
		d.p[i] = 1024
	}
	for _, b := range src[1:5] {
		d.code = d.code<<8 | uint32(b)
	}
	state, rep0, rep1, rep2, rep3, at, told := 0, 0, 0, 0, 0, 0, 0
	for at < size {
		if d.at > last {
			return nil, errCorrupt
		}
		if at-told >= step {
			tick(at - told)
			told = at
		}
		pos := at & 3
		if d.bit(isMatch+state<<4+pos) == 0 {
			before := 0
			if at > 0 {
				before = int(out[at-1])
			}
			base := literal + 768*(before>>5)
			m := 1
			if state >= 7 {
				old := int(out[at-rep0-1])
				for m < 256 {
					expected := old >> 7 & 1
					old <<= 1
					b := d.bit(base + (1+expected)<<8 + m)
					m = m<<1 | b
					if b != expected {
						break
					}
				}
			}
			out[at] = byte(d.tree(base, m, 256))
			at++
			switch {
			case state < 4:
				state = 0
			case state < 10:
				state -= 3
			default:
				state -= 6
			}
			continue
		}
		n := 0
		if d.bit(isRep+state) == 0 {
			rep3, rep2, rep1 = rep2, rep1, rep0
			n = d.length(lenAt, pos)
			if state < 7 {
				state = 7
			} else {
				state = 10
			}
			slot := d.tree(slotAt+min(n-2, 3)<<6, 1, 64) - 64
			if slot < 4 {
				rep0 = slot
			} else {
				k := slot>>1 - 1
				rep0 = (2 | slot&1) << k
				if slot < 14 {
					rep0 += d.treeLow(special+rep0-slot, k)
				} else {
					rep0 += d.direct(k-4) << 4
					rep0 += d.treeLow(align, 4)
				}
			}
		} else {
			if d.bit(isRep0+state) == 0 {
				if d.bit(isRep0Long+state<<4+pos) == 0 {
					if rep0 >= at {
						return nil, errCorrupt
					}
					out[at] = out[at-rep0-1]
					at++
					if state < 7 {
						state = 9
					} else {
						state = 11
					}
					continue
				}
			} else {
				dist := rep1
				if d.bit(isRep1+state) != 0 {
					dist = rep2
					if d.bit(isRep2+state) != 0 {
						dist = rep3
						rep3 = rep2
					}
					rep2 = rep1
				}
				rep1 = rep0
				rep0 = dist
			}
			n = d.length(repLen, pos)
			if state < 7 {
				state = 8
			} else {
				state = 11
			}
		}
		if rep0 >= at || n > size-at {
			return nil, errCorrupt
		}
		from := at - rep0 - 1
		if rep0+1 >= n {
			copy(out[at:at+n], out[from:from+n])
		} else {
			to := out[at : at+n]
			for i, b := range out[from : from+n] {
				to[i] = b
			}
		}
		at += n
	}
	tick(size - told)
	return out, nil
}

func endsFar(b byte) bool { return b == 0 || b == 255 }

// unfilterX86 turns the absolute call targets that packing wrote back into relative ones.
func unfilterX86(d []byte) {
	mask, last, seen := 0, 0, false
	for at := 0; at+5 <= len(d); {
		if d[at]&0xFE != 0xE8 {
			at++
			continue
		}
		gap := at + 5
		if seen {
			gap = at - last
		}
		seen, last = true, at
		if gap > 5 {
			mask = 0
		} else {
			for range gap {
				mask = mask & 0x77 << 1
			}
		}
		top, k := d[at+4], mask>>1
		if !endsFar(top) || k > 4 || k == 3 {
			at++
			mask |= 1
			if endsFar(top) {
				mask |= 0x10
			}
			continue
		}
		from := uint32(top)<<24 | uint32(d[at+3])<<16 | uint32(d[at+2])<<8 | uint32(d[at+1])
		here := uint32(at + 5)
		to := from - here
		for mask != 0 {
			shift := uint32(16)
			switch k {
			case 0:
				shift = 0
			case 1:
				shift = 8
			case 4:
				shift = 24
			}
			if !endsFar(byte(to >> (24 - shift))) {
				break
			}
			from = to ^ (1<<(32-shift) - 1)
			to = from - here
		}
		d[at+4] = 0
		if to>>24&1 == 1 {
			d[at+4] = 255
		}
		d[at+3], d[at+2], d[at+1] = byte(to>>16), byte(to>>8), byte(to)
		at += 5
		mask = 0
	}
}
