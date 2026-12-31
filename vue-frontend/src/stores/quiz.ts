/**
 * 做题模块状态管理（V2 新增）
 */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import type { Question, Exam, GradeResult, WrongBookItem } from '@/types/quiz'

export const useQuizStore = defineStore('quiz', () => {
  // ======== State ========
  const currentExam = ref<Exam | null>(null)
  const currentQuestionIndex = ref(0)
  const answers = ref<Record<number, string>>({})  // question_id -> answer
  const gradeResults = ref<Record<number, GradeResult>>({})
  const timeLeft = ref(0)  // 秒
  const timerInterval = ref<ReturnType<typeof setInterval> | null>(null)
  const wrongBookItems = ref<WrongBookItem[]>([])
  const isSubmitting = ref(false)

  // ======== Getters ========
  const currentQuestion = computed(() => {
    if (!currentExam.value?.questions) return null
    return currentExam.value.questions[currentQuestionIndex.value] || null
  })

  const totalQuestions = computed(() => currentExam.value?.questions?.length || 0)

  const progress = computed(() => ({
    answered: Object.keys(answers.value).length,
    total: totalQuestions.value,
    percentage: totalQuestions.value > 0
      ? Math.round((Object.keys(answers.value).length / totalQuestions.value) * 100)
      : 0,
  }))

  const totalScore = computed(() => {
    return Object.values(gradeResults.value).reduce((sum, r) => sum + (r.score || 0), 0)
  })

  const isAllAnswered = computed(() =>
    currentExam.value?.questions?.every(q => answers.value[q.id] !== undefined) ?? false
  )

  // ======== Actions ========
  function setExam(exam: Exam) {
    currentExam.value = exam
    currentQuestionIndex.value = 0
    answers.value = {}
    gradeResults.value = {}
    timeLeft.value = 0
  }

  function setAnswer(questionId: number, answer: string) {
    answers.value[questionId] = answer
  }

  function setGradeResult(questionId: number, result: GradeResult) {
    gradeResults.value[questionId] = result
  }

  function nextQuestion() {
    if (currentQuestionIndex.value < totalQuestions.value - 1) {
      currentQuestionIndex.value++
    }
  }

  function prevQuestion() {
    if (currentQuestionIndex.value > 0) {
      currentQuestionIndex.value--
    }
  }

  function goToQuestion(index: number) {
    if (index >= 0 && index < totalQuestions.value) {
      currentQuestionIndex.value = index
    }
  }

  function startTimer(minutes: number) {
    timeLeft.value = minutes * 60
    if (timerInterval.value) clearInterval(timerInterval.value)
    timerInterval.value = setInterval(() => {
      if (timeLeft.value > 0) {
        timeLeft.value--
      } else {
        if (timerInterval.value) clearInterval(timerInterval.value)
      }
    }, 1000)
  }

  function stopTimer() {
    if (timerInterval.value) {
      clearInterval(timerInterval.value)
      timerInterval.value = null
    }
  }

  function setWrongBook(items: WrongBookItem[]) {
    wrongBookItems.value = items
  }

  function clear() {
    currentExam.value = null
    currentQuestionIndex.value = 0
    answers.value = {}
    gradeResults.value = {}
    timeLeft.value = 0
    stopTimer()
    wrongBookItems.value = []
    isSubmitting.value = false
  }

  return {
    currentExam, currentQuestionIndex, answers, gradeResults,
    timeLeft, timerInterval, wrongBookItems, isSubmitting,
    currentQuestion, totalQuestions, progress, totalScore, isAllAnswered,
    setExam, setAnswer, setGradeResult, nextQuestion, prevQuestion,
    goToQuestion, startTimer, stopTimer, setWrongBook, clear,
  }
})
