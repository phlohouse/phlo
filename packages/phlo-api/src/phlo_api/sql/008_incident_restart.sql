-- What an incident paused is started again once the incident is over.
ALTER TABLE phlo.incident_effect DROP CONSTRAINT IF EXISTS incident_effect_kind_check;
ALTER TABLE phlo.incident_effect ADD CONSTRAINT incident_effect_kind_check
    CHECK (kind IN ('notification', 'pause', 'resume'));
