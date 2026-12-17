import { useState, useEffect, useCallback } from 'react';
import { fetchProjects, createProject as apiCreateProject } from '../../api/projectsApi';
import type { Project } from './project.types';

const STORAGE_KEY = 'ai_office_active_project';

export function useProjects() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [activeProjectId, setActiveProjectId] = useState<string | null>(() => {
    return localStorage.getItem(STORAGE_KEY) || null;
  });
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadProjects = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const data = await fetchProjects();
      setProjects(data);
      // Restore or auto-select. Functional update: this callback is created once, so a captured
      // activeProjectId would be the page-load value and could override the user's selection.
      setActiveProjectId((current) =>
        !current || !data.find((p) => p.id === current) ? (data[0]?.id ?? null) : current
      );
    } catch (err) {
      console.error('[Projects] Failed to load projects:', err);
      setError(err instanceof Error ? err.message : 'Failed to load projects');
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    loadProjects();
  }, [loadProjects]);

  const selectProject = useCallback((id: string) => {
    setActiveProjectId(id);
    localStorage.setItem(STORAGE_KEY, id);
  }, []);

  const createNewProject = useCallback(async (name: string) => {
    try {
      const project = await apiCreateProject(name);
      setProjects((prev) => [...prev, project]);
      selectProject(project.id);
      return project;
    } catch (err) {
      throw err;
    }
  }, [selectProject]);

  const activeProject = projects.find((p) => p.id === activeProjectId) || null;

  return {
    projects,
    activeProject,
    activeProjectId,
    isLoading,
    error,
    selectProject,
    createNewProject,
    refresh: loadProjects,
  };
}
