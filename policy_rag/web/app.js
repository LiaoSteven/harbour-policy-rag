const byId = (id) => document.getElementById(id)
const askForm = byId("ask")
let session
let work
let loginAttempt = 0

function note(id, message, error = false) {
  const el = byId(id)
  el.textContent = message
  el.dataset.error = error
}

async function request(path, options = {}, access = session) {
  const headers = new Headers(options.headers)
  if (access) headers.set("Authorization", "Bearer " + access.token)
  if (typeof options.body === "string") headers.set("Content-Type", "application/json")
  const res = await fetch(path, { ...options, headers })
  if (!res.ok) {
    const data = await res.json().catch(() => ({}))
    throw new Error(typeof data.detail === "string" ? data.detail : "The request could not be completed.")
  }
  return res.json()
}

function addItem(parent, title, detail, body) {
  const item = document.createElement("li")
  const heading = document.createElement("h3")
  const meta = document.createElement("p")
  heading.textContent = title
  meta.textContent = detail
  meta.className = "meta"
  item.append(heading, meta)
  if (body) {
    const text = document.createElement("p")
    text.className = "excerpt"
    text.textContent = body
    item.append(text)
  }
  parent.append(item)
  return item
}

function showAnswer(result) {
  const answer = byId("answer")
  answer.replaceChildren()
  for (const part of result.answer.split(/(\[\d+\])/g)) {
    const match = part.match(/^\[(\d+)\]$/)
    const index = match ? Number(match[1]) : 0
    if (index > 0 && index <= result.citations.length) {
      const link = document.createElement("a")
      link.className = "reference"
      link.href = "#source-" + index
      link.textContent = part
      link.setAttribute("aria-label", "Go to source " + index)
      answer.append(link)
    } else {
      answer.append(part)
    }
  }
}

async function library(access = session) {
  const docs = await request("/api/documents", {}, access)
  if (session !== access) return
  const list = byId("documents")
  list.replaceChildren()
  for (const doc of docs) addItem(list, doc.name, doc.access + " · " + doc.chunks + " chunks")
}

function clearEvidence() {
  byId("answer").textContent = "Search the policy library to see an answer with sources."
  byId("answer").classList.add("empty")
  byId("method").textContent = ""
  byId("submitted-question").hidden = true
  byId("citations").replaceChildren()
  byId("ranking").replaceChildren()
  byId("rank-wrap").hidden = true
  byId("empty-evidence").hidden = false
}

async function signIn(user, password) {
  const sequence = ++loginAttempt
  work?.abort()
  session = undefined
  byId("submit").disabled = true
  byId("upload-wrap").hidden = true
  byId("documents").replaceChildren()
  note("upload-status", "")
  clearEvidence()
  note("ask-status", "Signing in…")
  try {
    const access = await request("/api/login", { method: "POST", body: JSON.stringify({ user, password }) }, null)
    if (sequence !== loginAttempt) return
    session = access
    byId("submit").disabled = false
    byId("upload-wrap").hidden = access.scope !== "analyst"
    note("ask-status", "")
    note("signin-status", "Signed in as " + access.user + ".")
    await library(access)
  } catch (err) {
    if (sequence !== loginAttempt) return
    note("ask-status", err.message, true)
    note("signin-status", err.message, true)
  }
}

for (const button of document.querySelectorAll("[data-question]")) {
  button.addEventListener("click", () => {
    const field = byId("question")
    field.value = button.dataset.question
    note("ask-status", "")
    field.focus()
  })
}

byId("question").addEventListener("invalid", () => note("ask-status", "Enter a question of at least four characters.", true))

askForm.addEventListener("submit", async (event) => {
  event.preventDefault()
  const access = session
  if (!access || byId("submit").disabled) return
  work = new AbortController()
  const question = byId("question").value.trim()
  byId("submit").disabled = true
  note("ask-status", "Searching the available documents…")
  try {
    const result = await request("/api/ask", {
      method: "POST", signal: work.signal,
      body: JSON.stringify({ question, mode: byId("mode").value }),
    }, access)
    if (session !== access) return
    showAnswer(result)
    byId("answer").classList.remove("empty")
    byId("submitted-question").textContent = "For “" + question + "”"
    byId("submitted-question").hidden = false
    byId("method").textContent = {
      extractive: "Extractive", llm: "Model answer", extractive_fallback: "Extractive fallback", none: "Abstained",
    }[result.generation]
    byId("citations").replaceChildren()
    byId("ranking").replaceChildren()
    byId("empty-evidence").hidden = result.citations.length > 0 || result.hits.length > 0
    byId("rank-wrap").hidden = result.hits.length === 0
    byId("rank-wrap").open = result.citations.length === 0 && result.hits.length > 0
    result.citations.forEach((hit, index) => {
      const item = addItem(
        byId("citations"), "[" + (index + 1) + "] " + hit.section, hit.document + " · " + hit.location, hit.text,
      )
      item.id = "source-" + (index + 1)
      item.tabIndex = -1
    })
    result.hits.forEach((hit) => addItem(
      byId("ranking"), hit.section, "BM25 " + hit.bm25.toFixed(2) + " · Cosine " +
      hit.cosine.toFixed(3) + " · RRF " + hit.rrf.toFixed(4), hit.document + " · " + hit.location,
    ))
    note("ask-status", "")
  } catch (err) {
    if (session === access) note("ask-status", err.message, true)
  } finally {
    if (session === access) byId("submit").disabled = false
  }
})

byId("upload").addEventListener("submit", async (event) => {
  event.preventDefault()
  const form = event.currentTarget
  const button = form.querySelector("button")
  const access = session
  const file = form.elements.file.files[0]
  if (!file || !access || button.disabled) return
  button.disabled = true
  note("upload-status", "Extracting and indexing…")
  try {
    const query = new URLSearchParams({ filename: file.name, access: form.elements.scope.value })
    const doc = await request("/api/documents?" + query, { method: "POST", body: file }, access)
    if (session !== access) return
    await library(access)
    if (session !== access) return
    note("upload-status", (doc.created ? "Indexed " : "Already indexed ") + doc.name + " · " + doc.chunks + " chunks.")
    form.reset()
  } catch (err) {
    if (session === access) note("upload-status", err.message, true)
  } finally {
    button.disabled = false
  }
})

byId("account").addEventListener("change", ({ target }) => signIn(target.value, target.value + "-demo"))
byId("signin").addEventListener("submit", (event) => {
  event.preventDefault()
  const { user, password } = event.currentTarget.elements
  signIn(user.value, password.value)
})

try {
  const config = await request("/api/config", {}, null)
  byId("demo-control").hidden = !config.demo
  byId("signin").hidden = config.demo
  if (config.demo) await signIn("staff", "staff-demo")
} catch (err) {
  note("ask-status", err.message, true)
}
