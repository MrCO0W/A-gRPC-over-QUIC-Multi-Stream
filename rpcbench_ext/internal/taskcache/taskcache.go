// Package taskcache implements the Task Cache of experiment T: a task template
// (system prompt, tool schema, response format) is registered once per stream
// and afterwards referred to by its SHA-256 identifier (TaskID, 32 bytes).
// Optionally the observations are packed with DEFLATE using a dictionary that
// both gateways derive deterministically (Dict), the standard-library
// counterpart of a shared Zstd dictionary.
package taskcache

import (
	"bytes"
	"compress/flate"
	"crypto/sha256"
	"fmt"
	"io"
	"os"
	"sync"

	"github.com/MrCO0W/A-gRPC-over-QUIC-Multi-Stream/rpcbench_ext/internal/sensor"
	"github.com/MrCO0W/A-gRPC-over-QUIC-Multi-Stream/rpcbench_ext/internal/wire"
)

// ID returns the TaskID of a template.
func ID(tmpl string) [32]byte { return sha256.Sum256([]byte(tmpl)) }

// Load reads a template file.
func Load(path string) (string, error) {
	b, err := os.ReadFile(path)
	if err != nil {
		return "", fmt.Errorf("taskcache: read template: %w", err)
	}
	return string(b), nil
}

var (
	dictOnce sync.Once
	dict     []byte
)

// Dict is a deterministic dictionary of typical encoded measurements. Both
// sides build it the same way, so nothing has to be shipped.
func Dict() []byte {
	dictOnce.Do(func() {
		var buf bytes.Buffer
		base := int64(1_760_000_000_000_000_000)
		for k := range sensor.Kinds {
			kd := sensor.Kinds[k]
			items := make([]wire.Measurement, 20)
			for i := range items {
				items[i] = wire.Measurement{
					SensorID: fmt.Sprintf("%s-%04d", kd.Name, i+1),
					Kind:     kd.Name,
					Value:    kd.Base + float64(i)*kd.Noise,
					Unit:     kd.Unit,
					TsUnixNs: base + int64(i)*1_000_000,
					Seq:      uint64(1000 + i),
				}
			}
			b := wire.Batch{Items: items}
			buf.Write(b.Marshal())
		}
		dict = buf.Bytes()
		if len(dict) > 32*1024 {
			dict = dict[len(dict)-32*1024:]
		}
	})
	return dict
}

// Pack encodes items as a Batch body and compresses it with the dictionary.
func Pack(items []wire.Measurement) []byte {
	b := wire.Batch{Items: items}
	raw := b.Marshal()
	var out bytes.Buffer
	w, _ := flate.NewWriterDict(&out, flate.BestSpeed, Dict())
	_, _ = w.Write(raw)
	_ = w.Close()
	return out.Bytes()
}

// Unpack reverses Pack.
func Unpack(data []byte) ([]wire.Measurement, error) {
	r := flate.NewReaderDict(bytes.NewReader(data), Dict())
	raw, err := io.ReadAll(r)
	if err != nil {
		return nil, err
	}
	var b wire.Batch
	if err := b.Unmarshal(raw); err != nil {
		return nil, err
	}
	return b.Items, nil
}

// Store keeps registered templates by TaskID.
type Store struct {
	mu sync.RWMutex
	m  map[[32]byte]string
}

func NewStore() *Store { return &Store{m: map[[32]byte]string{}} }

func (s *Store) Put(id [32]byte, t string) {
	s.mu.Lock()
	s.m[id] = t
	s.mu.Unlock()
}

func (s *Store) Get(id [32]byte) (string, bool) {
	s.mu.RLock()
	t, ok := s.m[id]
	s.mu.RUnlock()
	return t, ok
}
