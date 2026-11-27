ALTER TABLE agent_run
    DROP INDEX uq_agent_active_conversation,
    DROP COLUMN active_conversation_id,
    MODIFY status VARCHAR(32) NOT NULL,
    ADD COLUMN active_conversation_id BIGINT GENERATED ALWAYS AS
        (CASE WHEN status IN ('running', 'awaiting_approval', 'awaiting_browser_resume')
              THEN conversation_id ELSE NULL END) STORED,
    ADD UNIQUE INDEX uq_agent_active_conversation (active_conversation_id);
