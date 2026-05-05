package tracker

import (
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"sort"
	"sync"
	"time"
)

type MemoryStore struct {
	mu sync.RWMutex

	submissions       map[string]*Submission
	submissionsByBlob map[string]string
	childrenByParent  map[string][]string
	parentsByChild    map[string][]string

	studies     map[string]*Study
	experiments map[string]*Experiment
	plans       map[string][]*Plan
	vitalSigns  []*VitalSign
}

func NewMemoryStore() *MemoryStore {
	store := &MemoryStore{}
	store.Reset()
	return store
}

func (s *MemoryStore) Reset() {
	s.mu.Lock()
	defer s.mu.Unlock()

	s.submissions = make(map[string]*Submission)
	s.submissionsByBlob = make(map[string]string)
	s.childrenByParent = make(map[string][]string)
	s.parentsByChild = make(map[string][]string)
	s.studies = make(map[string]*Study)
	s.experiments = make(map[string]*Experiment)
	s.plans = make(map[string][]*Plan)
	s.vitalSigns = nil
}

func (s *MemoryStore) AddStudy(project, study string, participants []string) *Study {
	s.mu.Lock()
	defer s.mu.Unlock()

	now := time.Now().UTC()
	result := &Study{
		Name:         study,
		Project:      project,
		Participants: append([]string(nil), participants...),
		CreatedAt:    now,
	}
	s.studies[studyKey(project, study)] = result
	return cloneStudy(result)
}

func (s *MemoryStore) AddExperiment(project, study, name string, participants map[string]string) *Experiment {
	s.mu.Lock()
	defer s.mu.Unlock()

	now := time.Now().UTC()
	result := &Experiment{
		Name:         name,
		Project:      project,
		Study:        study,
		Participants: cloneStringMap(participants),
		CreatedAt:    now,
	}
	s.experiments[experimentKey(project, study, name)] = result
	return cloneExperiment(result)
}

func (s *MemoryStore) AddSubmission(
	project string,
	study string,
	experiment string,
	participant string,
	parentIDs []string,
	customField map[string]any,
) *Submission {
	s.mu.Lock()
	defer s.mu.Unlock()

	now := time.Now().UTC()
	id := newUUID()
	blobID := newUUID()
	result := &Submission{
		ID:          id,
		BlobID:      blobID,
		State:       "registered",
		Project:     project,
		Study:       study,
		Experiment:  experiment,
		Participant: participant,
		CustomField: cloneAnyMap(customField),
		ParentIDs:   append([]string(nil), parentIDs...),
		CreatedAt:   now,
	}
	s.submissions[id] = result
	s.submissionsByBlob[blobID] = id
	for _, parentID := range parentIDs {
		s.childrenByParent[parentID] = append(s.childrenByParent[parentID], id)
		s.parentsByChild[id] = append(s.parentsByChild[id], parentID)
	}
	return cloneSubmission(result)
}

func (s *MemoryStore) ListSubmissions(project, study, experiment string) []*Submission {
	s.mu.RLock()
	defer s.mu.RUnlock()

	results := make([]*Submission, 0)
	for _, submission := range s.submissions {
		if submission.Project == project && submission.Study == study && submission.Experiment == experiment {
			results = append(results, cloneSubmission(submission))
		}
	}
	sortSubmissions(results)
	return results
}

func (s *MemoryStore) RootSubmission(project, study, experiment string) (*Submission, bool) {
	results := s.ListSubmissions(project, study, experiment)
	if len(results) == 0 {
		return nil, false
	}
	return results[0], true
}

func (s *MemoryStore) CustomField(submissionID string) (map[string]any, bool) {
	s.mu.RLock()
	defer s.mu.RUnlock()

	submission, ok := s.submissions[submissionID]
	if !ok {
		return nil, false
	}
	return cloneAnyMap(submission.CustomField), true
}

func (s *MemoryStore) Parents(submissionID string) []*Submission {
	s.mu.RLock()
	defer s.mu.RUnlock()

	parentIDs := s.parentsByChild[submissionID]
	results := make([]*Submission, 0, len(parentIDs))
	for _, parentID := range parentIDs {
		if parent, ok := s.submissions[parentID]; ok {
			results = append(results, cloneSubmission(parent))
		}
	}
	sortSubmissions(results)
	return results
}

func (s *MemoryStore) Children(submissionID string) []*Submission {
	s.mu.RLock()
	defer s.mu.RUnlock()

	childIDs := s.childrenByParent[submissionID]
	results := make([]*Submission, 0, len(childIDs))
	for _, childID := range childIDs {
		if child, ok := s.submissions[childID]; ok {
			results = append(results, cloneSubmission(child))
		}
	}
	sortSubmissions(results)
	return results
}

func (s *MemoryStore) UpdateBlobState(blobID, state string) (*Submission, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()

	submissionID, ok := s.submissionsByBlob[blobID]
	if !ok {
		return nil, false
	}
	submission, ok := s.submissions[submissionID]
	if !ok {
		return nil, false
	}
	submission.State = state
	submission.UpdatedAt = time.Now().UTC()
	return cloneSubmission(submission), true
}

func (s *MemoryStore) AddPlan(
	project string,
	study string,
	experiment string,
	name string,
	action string,
	effectiveTime time.Time,
) *Plan {
	s.mu.Lock()
	defer s.mu.Unlock()

	now := time.Now().UTC()
	if effectiveTime.IsZero() {
		effectiveTime = now
	}
	result := &Plan{
		ID:            newUUID(),
		Name:          name,
		Project:       project,
		Study:         study,
		Experiment:    experiment,
		Action:        action,
		EffectiveTime: effectiveTime,
		CreatedAt:     now,
	}
	key := experimentKey(project, study, experiment)
	s.plans[key] = append(s.plans[key], result)
	return clonePlan(result)
}

func (s *MemoryStore) CurrentPlan(project, study, experiment string) (*Plan, bool) {
	s.mu.RLock()
	defer s.mu.RUnlock()

	plans := s.plans[experimentKey(project, study, experiment)]
	if len(plans) == 0 {
		return nil, false
	}
	return clonePlan(plans[len(plans)-1]), true
}

func (s *MemoryStore) AddVitalSign(project, study, participant string, vitalSign map[string]any) *VitalSign {
	s.mu.Lock()
	defer s.mu.Unlock()

	result := &VitalSign{
		ID:          newUUID(),
		Project:     project,
		Study:       study,
		Participant: participant,
		VitalSign:   cloneAnyMap(vitalSign),
		CreatedAt:   time.Now().UTC(),
	}
	s.vitalSigns = append(s.vitalSigns, result)
	return cloneVitalSign(result)
}

func studyKey(project, study string) string {
	return fmt.Sprintf("%s/%s", project, study)
}

func experimentKey(project, study, experiment string) string {
	return fmt.Sprintf("%s/%s/%s", project, study, experiment)
}

func sortSubmissions(submissions []*Submission) {
	sort.Slice(submissions, func(i, j int) bool {
		return submissions[i].CreatedAt.Before(submissions[j].CreatedAt)
	})
}

func cloneSubmission(in *Submission) *Submission {
	if in == nil {
		return nil
	}
	out := *in
	out.CustomField = cloneAnyMap(in.CustomField)
	out.ParentIDs = append([]string(nil), in.ParentIDs...)
	return &out
}

func clonePlan(in *Plan) *Plan {
	if in == nil {
		return nil
	}
	out := *in
	return &out
}

func cloneVitalSign(in *VitalSign) *VitalSign {
	if in == nil {
		return nil
	}
	out := *in
	out.VitalSign = cloneAnyMap(in.VitalSign)
	return &out
}

func cloneStudy(in *Study) *Study {
	if in == nil {
		return nil
	}
	out := *in
	out.Participants = append([]string(nil), in.Participants...)
	return &out
}

func cloneExperiment(in *Experiment) *Experiment {
	if in == nil {
		return nil
	}
	out := *in
	out.Participants = cloneStringMap(in.Participants)
	return &out
}

func cloneAnyMap(in map[string]any) map[string]any {
	if in == nil {
		return nil
	}
	out := make(map[string]any, len(in))
	for key, value := range in {
		out[key] = value
	}
	return out
}

func cloneStringMap(in map[string]string) map[string]string {
	if in == nil {
		return nil
	}
	out := make(map[string]string, len(in))
	for key, value := range in {
		out[key] = value
	}
	return out
}

func newUUID() string {
	var b [16]byte
	if _, err := rand.Read(b[:]); err != nil {
		panic(err)
	}
	b[6] = (b[6] & 0x0f) | 0x40
	b[8] = (b[8] & 0x3f) | 0x80
	encoded := hex.EncodeToString(b[:])
	return fmt.Sprintf(
		"%s-%s-%s-%s-%s",
		encoded[0:8],
		encoded[8:12],
		encoded[12:16],
		encoded[16:20],
		encoded[20:32],
	)
}
