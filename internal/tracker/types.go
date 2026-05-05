package tracker

import "time"

type Submission struct {
	ID          string         `json:"id"`
	BlobID      string         `json:"blob_id"`
	State       string         `json:"state"`
	Project     string         `json:"project,omitempty"`
	Study       string         `json:"study,omitempty"`
	Experiment  string         `json:"experiment,omitempty"`
	Participant string         `json:"participant,omitempty"`
	CustomField map[string]any `json:"custom_field,omitempty"`
	ParentIDs   []string       `json:"parent_id_list,omitempty"`
	CreatedAt   time.Time      `json:"created_at"`
	UpdatedAt   time.Time      `json:"updated_at,omitempty"`
}

type Plan struct {
	ID            string    `json:"id"`
	Name          string    `json:"name,omitempty"`
	Project       string    `json:"project,omitempty"`
	Study         string    `json:"study,omitempty"`
	Experiment    string    `json:"experiment,omitempty"`
	Action        string    `json:"action,omitempty"`
	EffectiveTime time.Time `json:"effective_time"`
	CreatedAt     time.Time `json:"created_at"`
}

type VitalSign struct {
	ID          string         `json:"id"`
	Project     string         `json:"project,omitempty"`
	Study       string         `json:"study,omitempty"`
	Participant string         `json:"participant,omitempty"`
	VitalSign   map[string]any `json:"vital_sign,omitempty"`
	CreatedAt   time.Time      `json:"created_at"`
}

type Study struct {
	Name         string    `json:"name"`
	Project      string    `json:"project"`
	Participants []string  `json:"participants,omitempty"`
	CreatedAt    time.Time `json:"created_at"`
}

type Experiment struct {
	Name         string            `json:"name"`
	Project      string            `json:"project"`
	Study        string            `json:"study"`
	Participants map[string]string `json:"participants,omitempty"`
	CreatedAt    time.Time         `json:"created_at"`
}
