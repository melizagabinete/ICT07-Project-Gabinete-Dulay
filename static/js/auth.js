/* Login / signup: client-side validation + role-based field toggling. */
(function () {
  'use strict';
  const login = document.getElementById('login-form');
  if (login) {
    login.addEventListener('submit', (e) => {
      if (!login.checkValidity()) { e.preventDefault(); e.stopPropagation(); }
      login.classList.add('was-validated');
    });
  }

  const form = document.getElementById('signup-form');
  if (!form) return;
  const studentBox = document.getElementById('student-fields');
  const advisorBox = document.getElementById('advisor-fields');
  const studentNames = ['company_name', 'advisor', 'required_hours', 'start_date', 'end_date'];
  const pw1 = form.elements['password1'];
  const pw2 = form.elements['password2'];

  function applyRole() {
    const role = form.querySelector('input[name="role"]:checked').value;
    const isStudent = role === 'student';
    studentBox.classList.toggle('d-none', !isStudent);
    advisorBox.classList.toggle('d-none', isStudent);
    studentNames.forEach((n) => { form.elements[n].required = isStudent; });
    form.elements['invite_code'].required = !isStudent;
  }

  function checkPasswords() {
    pw2.setCustomValidity(pw1.value && pw1.value !== pw2.value ? 'Passwords do not match' : '');
  }

  function checkDates() {
    const s = form.elements['start_date'], e = form.elements['end_date'];
    e.setCustomValidity(s.value && e.value && e.value <= s.value ? 'End date must be after start date' : '');
  }

  form.querySelectorAll('input[name="role"]').forEach((r) => r.addEventListener('change', applyRole));
  [pw1, pw2].forEach((i) => i.addEventListener('input', checkPasswords));
  ['start_date', 'end_date'].forEach((n) => form.elements[n].addEventListener('input', checkDates));
  pw1.setAttribute('minlength', '8');

  form.addEventListener('submit', (e) => {
    checkPasswords(); checkDates();
    if (!form.checkValidity()) { e.preventDefault(); e.stopPropagation(); }
    form.classList.add('was-validated');
  });
  applyRole();
})();
