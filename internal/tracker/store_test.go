package tracker

import (
	"testing"
	"time"
)

func TestMemoryStoreClonesSubmissionsCustomFieldsAndRelations(t *testing.T) {
	store := NewMemoryStore()
	root := store.AddSubmission("proj1", "study1", "exp1", "site1", nil, map[string]any{"round": 0})
	parentIDs := []string{root.ID}
	customField := map[string]any{"accuracy": 0.9}

	child := store.AddSubmission("proj1", "study1", "exp1", "site2", parentIDs, customField)
	parentIDs[0] = "mutated-parent"
	customField["accuracy"] = 0.1
	child.ParentIDs[0] = "mutated-child"
	child.CustomField["accuracy"] = 0.2

	storedCustomField, ok := store.CustomField(child.ID)
	if !ok {
		t.Fatal("custom field not found")
	}
	if storedCustomField["accuracy"] != 0.9 {
		t.Fatalf("custom field = %v, want original value", storedCustomField["accuracy"])
	}
	storedCustomField["accuracy"] = 0.3

	storedCustomField, _ = store.CustomField(child.ID)
	if storedCustomField["accuracy"] != 0.9 {
		t.Fatalf("custom field was mutated through clone: %v", storedCustomField["accuracy"])
	}

	parents := store.Parents(child.ID)
	if len(parents) != 1 || parents[0].ID != root.ID {
		t.Fatalf("parents = %#v, want root", parents)
	}
	children := store.Children(root.ID)
	if len(children) != 1 || children[0].ID != child.ID {
		t.Fatalf("children = %#v, want child", children)
	}
}

func TestMemoryStoreListsFiltersAndRootSubmission(t *testing.T) {
	store := NewMemoryStore()
	root := store.AddSubmission("proj1", "study1", "exp1", "site1", nil, nil)
	store.AddSubmission("proj1", "study1", "exp2", "site1", nil, nil)
	child := store.AddSubmission("proj1", "study1", "exp1", "site2", []string{root.ID}, nil)

	submissions := store.ListSubmissions("proj1", "study1", "exp1")
	if len(submissions) != 2 {
		t.Fatalf("len submissions = %d, want 2", len(submissions))
	}
	if submissions[0].ID != root.ID || submissions[1].ID != child.ID {
		t.Fatalf("submissions not sorted by creation time: %#v", submissions)
	}

	rootSubmission, ok := store.RootSubmission("proj1", "study1", "exp1")
	if !ok {
		t.Fatal("root submission not found")
	}
	if rootSubmission.ID != root.ID {
		t.Fatalf("root = %s, want %s", rootSubmission.ID, root.ID)
	}

	_, ok = store.RootSubmission("proj1", "study1", "missing")
	if ok {
		t.Fatal("unexpected root submission for missing experiment")
	}
}

func TestMemoryStoreUpdatesBlobStateAndResets(t *testing.T) {
	store := NewMemoryStore()
	submission := store.AddSubmission("proj1", "study1", "exp1", "site1", nil, nil)

	updated, ok := store.UpdateBlobState(submission.BlobID, "uploaded")
	if !ok {
		t.Fatal("blob state was not updated")
	}
	if updated.State != "uploaded" {
		t.Fatalf("state = %s, want uploaded", updated.State)
	}
	if updated.UpdatedAt.IsZero() {
		t.Fatal("updated_at was not set")
	}

	if _, ok := store.UpdateBlobState("missing", "uploaded"); ok {
		t.Fatal("unexpected update for missing blob")
	}

	store.Reset()
	if submissions := store.ListSubmissions("proj1", "study1", "exp1"); len(submissions) != 0 {
		t.Fatalf("submissions after reset = %d, want 0", len(submissions))
	}
}

func TestMemoryStoreStudiesExperimentsPlansAndVitalSignsUseClones(t *testing.T) {
	store := NewMemoryStore()
	study := store.AddStudy("proj1", "study1", []string{"site1", "site2"})
	study.Participants[0] = "mutated"
	storedStudy := store.AddStudy("proj1", "study2", []string{"site3"})
	if storedStudy.Participants[0] != "site3" {
		t.Fatalf("study participants = %#v", storedStudy.Participants)
	}

	experiment := store.AddExperiment("proj1", "study1", "exp1", map[string]string{"site1": "trainer"})
	experiment.Participants["site1"] = "mutated"
	storedExperiment := store.AddExperiment("proj1", "study1", "exp2", map[string]string{"site2": "aggregator"})
	if storedExperiment.Participants["site2"] != "aggregator" {
		t.Fatalf("experiment participants = %#v", storedExperiment.Participants)
	}

	firstPlanTime := time.Date(2026, 5, 5, 12, 0, 0, 0, time.UTC)
	store.AddPlan("proj1", "study1", "exp1", "plan-1", "wait", firstPlanTime)
	latest := store.AddPlan("proj1", "study1", "exp1", "plan-2", "go", time.Time{})
	latest.Action = "mutated"

	currentPlan, ok := store.CurrentPlan("proj1", "study1", "exp1")
	if !ok {
		t.Fatal("current plan not found")
	}
	if currentPlan.Action != "go" {
		t.Fatalf("current plan action = %s, want go", currentPlan.Action)
	}
	if currentPlan.EffectiveTime.IsZero() {
		t.Fatal("default effective time was not set")
	}

	vitalSign := store.AddVitalSign("proj1", "study1", "site1", map[string]any{"cpu": 1})
	vitalSign.VitalSign["cpu"] = 2
	secondVitalSign := store.AddVitalSign("proj1", "study1", "site1", map[string]any{"cpu": 3})
	if secondVitalSign.VitalSign["cpu"] != 3 {
		t.Fatalf("vital sign = %#v", secondVitalSign.VitalSign)
	}

	if _, ok := store.CurrentPlan("proj1", "study1", "missing"); ok {
		t.Fatal("unexpected plan for missing experiment")
	}
}
