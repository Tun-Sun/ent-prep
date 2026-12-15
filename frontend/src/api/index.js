import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  headers: { 'Content-Type': 'application/json' },
})

// Добавляем JWT токен к каждому запросу
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('access_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

let refreshPromise = null

// Обновляем токен при 401
api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config
    if (error.response?.status === 401 && !originalRequest._retry) {
      originalRequest._retry = true
      const refresh = localStorage.getItem('refresh_token')
      if (refresh) {
        try {
          if (!refreshPromise) {
            refreshPromise = axios.post('/api/auth/refresh/', { refresh })
              .then((res) => {
                localStorage.setItem('access_token', res.data.access)
                if (res.data.refresh) {
                  localStorage.setItem('refresh_token', res.data.refresh)
                }
                return res.data.access
              })
              .finally(() => {
                refreshPromise = null
              })
          }
          const newAccess = await refreshPromise
          originalRequest.headers.Authorization = `Bearer ${newAccess}`
          return api(originalRequest)
        } catch {
          const inActiveTest = window.location.pathname.startsWith('/test/')
            && !window.location.pathname.startsWith('/test/result/')
          if (!inActiveTest) {
            localStorage.removeItem('access_token')
            localStorage.removeItem('refresh_token')
            window.location.href = '/login'
          }
        }
      }
    }
    return Promise.reject(error)
  }
)

// Auth
export const authAPI = {
  login: (data) => api.post('/auth/login/', data),
  register: (data) => api.post('/auth/register/', data),
  profile: () => api.get('/auth/profile/'),
  updateProfile: (data) => api.patch('/auth/profile/', data),
  uploadAvatar: (file) => {
    const fd = new FormData()
    fd.append('avatar', file)
    return api.patch('/auth/profile/', fd, { headers: { 'Content-Type': 'multipart/form-data' } })
  },
  updateProfileSubjects: (subjectIds) => api.put('/auth/profile/subjects/', { profile_subjects: subjectIds }),
  clearHistory: () => api.delete('/auth/profile/history/'),
  deleteAccount: (password) => api.delete('/auth/profile/account/', { data: { password } }),
  changePassword: (oldPassword, newPassword) => api.post('/auth/login/change-password/', { old_password: oldPassword, new_password: newPassword }),
  setPassword: (password) => api.post('/auth/login/set-password/', { password }),
  resetStudentPassword: (studentId, password) => api.post(`/auth/students/${studentId}/reset-password/`, password ? { password } : {}),
}

// Вход через Telegram: весь учебный чат сидит в Telegram, поэтому пароль и почта
// ученику не нужны — кнопка мессенджера и есть вход.
export const telegramAPI = {
  // `enabled: false` — на сервере нет бота: кнопки на экране показывать нельзя
  config: () => api.get('/auth/telegram/config/'),
  // payload — поля, которые прислал виджет Telegram (подпись `hash` обязана быть)
  login: (payload) => api.post('/auth/telegram/', payload),
}

// Subjects
export const subjectsAPI = {
  list: () => api.get('/subjects/'),
  /** Пробные варианты вместе с датами и статусом — даже если ещё не открыты */
  trials: () => api.get('/subjects/trials/'),
  /** Публичный список для экрана регистрации (без JWT) */
  forRegistration: () => api.get('/subjects/for-registration/'),
  retrieve: (id) => api.get(`/subjects/${id}/`),
  minimal: () => api.get('/subjects/minimal/'),
  topics: (subjectId) => api.get(`/subjects/${subjectId}/topics/`),
  createSubject: (data) => api.post('/subjects/', data),
  toggleVisibility: (id) => api.post(`/subjects/${id}/toggle_visibility/`),
  // Topics
  listTopics: (subjectId) => api.get(`/topics/?subject=${subjectId}`),
  createTopic: (data) => api.post('/topics/', data),
}

// Questions (CRUD для учителя)
export const questionsAPI = {
  list: (params) => api.get('/questions/', { params }),
  retrieve: (id) => api.get(`/questions/${id}/`),
  create: (data) => api.post('/questions/', data),
  update: (id, data) => api.put(`/questions/${id}/`, data),
  // точечная правка полей оцифровки из банка из книг
  patchBookScan: (id, data) => api.patch(`/questions/${id}/`, data),
  // откат правки — вернуть условие и ответ к снимку из оцифровки
  revertOcr: (id) => api.post(`/questions/${id}/revert-ocr/`),
  // пакетная приёмка: статус сразу по выбранным id или по всей текущей выборке
  // (params — те же фильтры списка, что видит человек на экране)
  bulkVerify: (params, body) => api.post('/questions/bulk-verify/', body, { params }),
  uploadImage: (id, file) => {
    const fd = new FormData()
    fd.append('file', file)
    return api.post(`/questions/${id}/image/`, fd, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },
  deleteImage: (id) => api.delete(`/questions/${id}/image/`),
  recalculate: (id) => api.post(`/questions/${id}/recalculate/`),
  delete: (id) => api.delete(`/questions/${id}/`),
}

// Конструктор урока: сборка четырёх блоков, публикация и приёмка результатов
export const assignmentsAPI = {
  list: (params) => api.get('/assignments/', { params }),
  detail: (id) => api.get(`/assignments/${id}/`),
  // payload: {title, subject, students, due_at, blocks: [{kind, question_ids}]}
  create: (data) => api.post('/assignments/', data),
  // предпросмотр набора для одного блока: размеры пула и сами задачи.
  // `kind` обязателен: у advanced/simplified ступень пулится по смыслу блока
  pick: (params) => api.get('/assignments/pick/', { params }),
  publish: (id) => api.post(`/assignments/${id}/publish/`),
  revoke: (id) => api.post(`/assignments/${id}/revoke/`),
  // матрица результатов: строки — ученики, колонки — блоки, плюс очередь pending_review
  matrix: (id) => api.get(`/assignments/${id}/matrix/`),
  // быстрый вердикт по строке очереди: {verdict: correct|partial|incorrect, note?}
  review: (answerId, data) => api.post(`/assignment-answers/${answerId}/review/`, data),
}

// Ученик: свои уроки, ответ по задаче и сдача блока. Другого пути посмотреть
// назначенное у него нет — банк задач ему закрыт
export const myAssignmentsAPI = {
  list: () => api.get('/my/assignments/'),
  detail: (id) => api.get(`/my/assignments/${id}/`),
  answer: (id, data) => api.post(`/my/assignments/${id}/answer/`, data),
  submit: (id, data) => api.post(`/my/assignments/${id}/submit/`, data),
  // карточка предпросмотра: человек уже в браузере, подпись урока его привязывает.
  // Ключи собирает здесь, а не на экране: сервер читает `assignment_id` и
  // `lesson_token`, своё написание он не опознаёт и отвечает 403 про подпись.
  joinPreview: (assignmentId, token) => api.post('/my/assignments/join-preview/',
    { assignment_id: String(assignmentId), lesson_token: token }),
}

// Импорт Excel
export const importAPI = {
  // Скачивание шаблона (возвращает blob)
  template: () => api.get('/import/template/', { responseType: 'blob' }),
  // Загрузка файла
  upload: (file, subjectId) => {
    const formData = new FormData()
    formData.append('file', file)
    formData.append('subject_id', subjectId)
    return api.post('/import/excel/', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },
  // Импорт по ссылке на Google Form
  importFromUrl: (data) => api.post('/import/google-forms-url/', data),
  // Предпросмотр по ссылке (dry-run)
  previewFromUrl: (data) => api.post('/import/google-forms-url/?dry_run=1', data),
}

// Tests
export const testsAPI = {
  start: (data) => api.post('/tests/start/', data),
  startEnt: (data) => api.post('/tests/start-ent/', data),
  resume: (subjectId) => api.get(`/tests/resume/${subjectId}/`),
  startTrial: (data) => api.post('/tests/start-trial/', data),
  trialOptions: (subjectId, params = {}) => api.get('/tests/trial-options/', { params: { subject_id: subjectId, ...params } }),
  trialAccess: (params) => api.get('/tests/trial-access/', { params }),
  grantTrialAccess: (data) => api.post('/tests/trial-access/', data),
  revokeTrialAccess: (studentId, subjectId) => api.delete('/tests/trial-access/', {
    params: { student_id: studentId, subject_id: subjectId },
  }),
  trialAccessStats: (params) => api.get('/tests/trial-access/stats/', { params }),
  answer: (sessionId, data) => api.post(`/tests/${sessionId}/answer/`, data),
  answerBulk: (sessionId, data) => api.post(`/tests/${sessionId}/answers/bulk/`, data),
  toggleFlag: (sessionId, data) => api.post(`/tests/${sessionId}/flag/`, data),
  retryMistakes: (sessionId) => api.post(`/tests/${sessionId}/retry-mistakes/`),
  finish: (sessionId) => api.post(`/tests/${sessionId}/finish/`),
  state: (sessionId) => api.get(`/tests/${sessionId}/state/`),
  result: (sessionId) => api.get(`/tests/${sessionId}/result/`),
  resultPdf: (sessionId) => api.get(`/tests/${sessionId}/report.pdf/`, { responseType: 'blob' }),
  sendTelegram: (sessionId) => api.post(`/tests/${sessionId}/send-telegram/`),
  history: () => api.get('/tests/history/'),
  // Teacher endpoints
  teacherHistory: (params) => api.get('/tests/teacher/history/', { params }),
  teacherStudentHistory: (studentId) => api.get(`/tests/teacher/student/${studentId}/history/`),
  teacherResult: (sessionId) => api.get(`/tests/teacher/result/${sessionId}/`),
  teacherResultPdf: (sessionId) => api.get(`/tests/teacher/result/${sessionId}/report.pdf/`, { responseType: 'blob' }),
  aiExplain: (sessionId, data) => api.post(`/tests/${sessionId}/ai-explain/`, data),
  preview: (data) => api.post('/tests/preview/', data),
  authorialTests: () => api.get('/tests/authorial-tests/'),
  authorialTestQuestions: (formId) => api.get(`/tests/authorial-tests/${formId}/questions/`),
  deleteAuthorialTest: (formId) => api.delete(`/tests/authorial-tests/${formId}/`),
  startDuel: (duelId) => api.post(`/gamification/duels/${duelId}/play/`),
}

// Dashboard
export const dashboardAPI = {
  student: () => api.get('/dashboard/student/'),
  teacher: (params) => api.get('/dashboard/teacher/', { params }),
  teacherStudents: (params = {}) => api.get('/dashboard/teacher/students/', { params }),
  teacherAnalytics: (params) => api.get('/dashboard/teacher/analytics/', { params }),
  leaderboard: (params) => api.get('/dashboard/leaderboard/', { params }),
  dashboardSubjects: () => api.get('/dashboard/teacher/dashboard-subjects/'),
  updateDashboardSubjects: (subjectIds) => api.put('/dashboard/teacher/dashboard-subjects/', { subject_ids: subjectIds }),
  weakTopics: () => api.get('/dashboard/student/weak-topics/'),
  entForecast: () => api.get('/dashboard/student/ent-forecast/'),
  nuetForecast: () => api.get('/dashboard/student/nuet-forecast/'),
  studentReportPdf: (studentId) => api.get(`/dashboard/teacher/students/${studentId}/report.pdf/`, { responseType: 'blob' }),
}

// Gamification
export const gamificationAPI = {
  achievements: () => api.get('/gamification/achievements/'),
  duels: () => api.get('/gamification/duels/'),
  createDuel: (data) => api.post('/gamification/duels/', data),
  respondDuel: (duelId, action) => api.post(`/gamification/duels/${duelId}/respond/`, { action }),
  duelOpponents: (search) => api.get('/gamification/duels/opponents/', { params: search ? { search } : {} }),
}

export const grantCalcAPI = {
  calculate: (params) => api.get('/grant-calc/', { params }),
  types: () => api.get('/grant-calc/types/'),
}

export const adminAPI = {
  users: (params) => api.get('/auth/admin/users/', { params }),
  updateUser: (id, data) => api.patch(`/auth/admin/users/${id}/`, data),
  deleteUser: (id) => api.delete(`/auth/admin/users/${id}/delete/`),
  settings: () => api.get('/auth/admin/settings/'),
  updateSetting: (id, data) => api.patch(`/auth/admin/settings/${id}/`, data),
  createSetting: (data) => api.post('/auth/admin/settings/', data),
  inviteCode: () => api.get('/auth/admin/invite-code/'),
  audit: (params) => api.get('/auth/admin/audit/', { params }),
}

// Groups (учительские группы)
export const groupsAPI = {
  list: () => api.get('/auth/groups/'),
  publicList: () => api.get('/auth/groups/public/'),
  create: (name) => api.post('/auth/groups/', { name }),
  detail: (id) => api.get(`/auth/groups/${id}/`),
  update: (id, data) => api.patch(`/auth/groups/${id}/`, data),
  delete: (id) => api.delete(`/auth/groups/${id}/`),
  addStudents: (id, studentIds) => api.post(`/auth/groups/${id}/students/`, { student_ids: studentIds }),
  removeStudent: (id, studentId) => api.delete(`/auth/groups/${id}/students/?student_id=${studentId}`),
  searchStudents: (query, groupId, status) => {
    let url = `/auth/students/search/?search=${query}`
    if (groupId) url += `&group_id=${groupId}`
    if (status) url += `&status=${status}`
    return api.get(url)
  },
  createStudent: (data) => api.post('/auth/students/create/', data),
  updateStudentSubjects: (studentId, subjectIds) =>
    api.put(`/auth/students/${studentId}/subjects/`, { profile_subjects: subjectIds }),
  updateStudentTracks: (studentId, track, extraTracks) =>
    api.put(`/auth/students/${studentId}/tracks/`, {
      track, extra_tracks: extraTracks,
    }),
  deactivateStudent: (studentId) => api.delete(`/auth/students/${studentId}/`),
  reactivateStudent: (studentId) => api.post(`/auth/students/${studentId}/reactivate/`),
  updateStudentName: (studentId, fullName) => api.put(`/auth/students/${studentId}/name/`, { full_name: fullName }),
}

// Оцифровка новых книг: загрузил PDF — сервер сам прогнал конвейер и положил черновики
export const ingestAPI = {
  list: () => api.get('/ingest/runs/'),
  detail: (id) => api.get(`/ingest/runs/${id}/`),
  start: (form) => api.post('/ingest/runs/', form, { headers: { 'Content-Type': 'multipart/form-data' } }),
}

export default api
