import { createApp } from 'vue';
import {
  createRouter,
  createWebHistory,
  type RouteLocationGeneric,
} from 'vue-router';
import App from './App.vue';
import OverviewView from './views/OverviewView.vue';
const TasksView = () => import('./views/TasksView.vue');
const RunsView = () => import('./views/RunsView.vue');
const ExperimentsView = () => import('./views/ExperimentsView.vue');
const DocumentsView = () => import('./views/DocumentsView.vue');
const SlidesView = () => import('./components/SlidesView.vue');
import AuthView from './components/AuthView.vue';
const TeamView = () => import('./views/TeamView.vue');
const ResultsView = () => import('./views/ResultsView.vue');
const ReferencesView = () => import('./views/ReferencesView.vue');
const ProjectSettingsView = () => import('./views/ProjectSettingsView.vue');
const BudgetView = () => import('./views/BudgetView.vue');
const MaterialsView = () => import('./views/MaterialsView.vue');
const TrashView = () => import('./views/TrashView.vue');
const RoadmapView = () => import('./views/RoadmapView.vue');
import '@fontsource/ibm-plex-sans/400.css';
import '@fontsource/ibm-plex-sans/500.css';
import '@fontsource/ibm-plex-sans/600.css';
import './style.css';
const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/join', name: 'join', component: AuthView },
    { path: '/reset-password', name: 'password-reset', component: () => import('./components/PasswordResetView.vue') },
    { path: '/account', name: 'account', component: () => import('./views/AccountView.vue') },
    { path: '/admin/users', name: 'admin-users', component: () => import('./views/AdminUsersView.vue') },
    {
      path: '/projects/:projectId/team',
      name: 'team',
      component: TeamView,
      props: true,
    },
    { path: '/', component: OverviewView },
    {
      path: '/projects/:projectId/materials',
      name: 'materials',
      component: MaterialsView,
      props: true,
    },
    {
      path: '/projects/:projectId/materials/doc/:itemId',
      name: 'materials-doc',
      component: DocumentsView,
      props: true,
    },
    {
      path: '/projects/:projectId/materials/deck/:itemId',
      name: 'materials-deck',
      component: SlidesView,
      props: true,
    },
    ...(['documents', 'slides'] as const).map((old) => ({
      path: `/projects/:projectId/${old}/:itemId?`,
      redirect: (to: RouteLocationGeneric) =>
        to.params.itemId
          ? {
              path: `/projects/${to.params.projectId}/materials/${old === 'documents' ? 'doc' : 'deck'}/${to.params.itemId}`,
              query: to.query,
              hash: to.hash,
            }
          : {
              path: `/projects/${to.params.projectId}/materials`,
              query: {
                ...to.query,
                kind: old === 'documents' ? 'doc' : 'deck',
              },
              hash: to.hash,
            },
    })),
    {
      path: '/projects/:projectId',
      redirect: (to) => `/projects/${to.params.projectId}/overview`,
    },
    ...Object.entries({
      overview: OverviewView,
      roadmap: RoadmapView,
      tasks: TasksView,
      runs: RunsView,
      experiments: ExperimentsView,
      results: ResultsView,
      references: ReferencesView,
      settings: ProjectSettingsView,
      budget: BudgetView,
      trash: TrashView,
    }).map(([name, component]) => ({
      path: `/projects/:projectId/${name}/:itemId?`,
      name,
      component,
      props: true,
    })),
  ],
});
const app = createApp(App).use(router);
app.mount('#app');
