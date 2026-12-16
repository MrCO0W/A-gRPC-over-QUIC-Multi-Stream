// Package ma holds the small pieces shared by agentsim and mastersim
// (experiment M: multi-agent service).
//
// A task request travels as an ordinary wire.Batch so that every existing
// transport (rest, h3, ...) carries it unchanged: the observations are the
// batch items, and one extra item of Kind "task_meta" carries TaskMeta as JSON
// in its Payload. The decision comes back as the Ack: Accepted says where it
// was decided (see Decided*), SrvUnixNs when.
package ma

import (
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"strconv"

	"github.com/MrCO0W/A-gRPC-over-QUIC-Multi-Stream/rpcbench_ext/internal/wire"
)

const MetaKind = "task_meta"

// Decided* values are returned in Ack.Accepted.
const (
	DecidedNone  = 0 // not a task (telemetry or warm-up)
	DecidedLocal = 1 // Edge Master local worker
	DecidedCloud = 2 // delegated to the Cloud Entity
)

// TaskMeta describes one task request.
type TaskMeta struct {
	Agent        string `json:"agent"`
	Event        int    `json:"event"`          // event index on that agent (-1 for poll without event)
	Kind         string `json:"kind"`           // new | reeval | naive | poll
	Seq          int    `json:"seq"`            // request number within the run
	IssuedNs     int64  `json:"issued_ns"`      // when the agent issued it
	DeadlineAtNs int64  `json:"deadline_at_ns"` // absolute decision deadline
	Delegated    bool   `json:"delegated,omitempty"`
}

// Attach appends the meta item to the batch.
func Attach(b *wire.Batch, m TaskMeta) {
	js, _ := json.Marshal(m)
	b.Items = append(b.Items, wire.Measurement{Kind: MetaKind, Payload: js})
}

// Extract returns the meta of a task batch, or ok=false for telemetry.
func Extract(b *wire.Batch) (m TaskMeta, ok bool) {
	for i := len(b.Items) - 1; i >= 0; i-- {
		if b.Items[i].Kind == MetaKind {
			if json.Unmarshal(b.Items[i].Payload, &m) == nil {
				return m, true
			}
		}
	}
	return m, false
}

// WriteJSONAtomic writes v to path via a temporary file and rename, so a
// reader (or a kill -9) never sees a half-written file.
func WriteJSONAtomic(path string, v any) error {
	tmp := path + ".tmp"
	f, err := os.Create(tmp)
	if err != nil {
		return err
	}
	enc := json.NewEncoder(f)
	enc.SetIndent("", " ")
	if err := enc.Encode(v); err != nil {
		f.Close()
		return err
	}
	if err := f.Close(); err != nil {
		return err
	}
	return os.Rename(tmp, path)
}

var repRe = regexp.MustCompile(`rep(\d+)`)

// RepFromPath returns the repetition number found in a path like
// .../xp_ma_ded_h3_n4_l1/rep3, or 0 when there is none.
func RepFromPath(p string) int {
	m := repRe.FindAllStringSubmatch(filepath.ToSlash(p), -1)
	if len(m) == 0 {
		return 0
	}
	n, _ := strconv.Atoi(m[len(m)-1][1])
	return n
}
