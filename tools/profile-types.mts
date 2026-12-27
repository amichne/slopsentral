// Shapes that `source/schemas/profiles` defines. A validator proves each one before use.

export interface WorkflowMarketplace {
  type: 'WORKFLOW_MARKETPLACE';
  name: string;
  provider: 'codex';
  source: string;
  entrypoint: string;
  scope: string;
}

export interface StandaloneSkillState {
  type: 'STANDALONE_SKILL_STATE';
  name: string;
  state: 'PRESENT' | 'ABSENT' | 'PRESERVE';
}

export interface WorkflowProfile {
  type: 'WORKFLOW_PROFILE';
  schemaVersion: 2;
  name: string;
  description: string;
  marketplaces: [WorkflowMarketplace];
  plugins: string[];
  standaloneSkills: StandaloneSkillState[];
  hookPolicy: { type: 'HOOK_POLICY'; mode: 'OFF' | 'ADVISORY' | 'ENFORCING' };
  reconciliation: {
    type: 'PLUGIN_RECONCILIATION';
    unselected: 'PRESERVE' | 'DISABLE_UNSELECTED' | 'REMOVE_UNSELECTED';
  };
  validation: { type: 'WORKFLOW_VALIDATION'; commands: string[] };
}

export type FileAbsent = { type: 'FILE_ABSENT' };
export type FileContent = { type: 'FILE_CONTENT'; sha256: string; sizeBytes: number; mode: number };
export type StoredFileContent = Omit<FileContent, 'type'> & {
  type: 'STORED_FILE_CONTENT';
  backupPath: string;
};

export type FileChange =
  | { type: 'FILE_CREATED'; target: string; before: FileAbsent; after: FileContent }
  | { type: 'FILE_REPLACED'; target: string; before: StoredFileContent; after: FileContent }
  | { type: 'FILE_REMOVED'; target: string; before: StoredFileContent; after: FileAbsent };

export type ProfileOperation =
  | { type: 'APPLY_PROFILE'; profileName: string }
  | { type: 'APPLY_REPOSITORY_PROFILE'; profileName: string; repositoryRoot: string }
  | { type: 'ROLLBACK_PROFILE'; profileName: string; reversesTransactionId: string };

export interface ProfileTransaction {
  type: 'PROFILE_TRANSACTION';
  schemaVersion: 1;
  id: string;
  createdAt: string;
  operation: ProfileOperation;
  lifecycle: { type: 'PREPARED_TRANSACTION' } | { type: 'COMMITTED_TRANSACTION'; committedAt: string };
  changes: [FileChange];
}
