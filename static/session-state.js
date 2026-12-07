const sessionStages = {
  REQUESTED: ['Solicitare înregistrată', 'Verificăm rezervarea și așteptăm ca agentul să preia sesiunea.', 0],
  ALLOCATING: ['Rezervăm calculatorul', 'Verificăm disponibilitatea plăcii alocate sesiunii tale.', 0],
  STOPPING_MINER: ['Eliberăm placa video', 'Așteptăm oprirea minerului asociat plăcii rezervate.', 1],
  PREPARING_GPU: ['Pregătim placa video', 'Agentul verifică placa video pentru alocarea către Ubuntu.', 1],
  CREATING_VM: ['Pregătim calculatorul', 'Pregătim stocarea și configurația sesiunii.', 2],
  BOOTING_VM: ['Ubuntu pornește', 'Așteptăm să răspundă sistemul de operare și să pornească desktopul. Această etapă poate dura câteva minute.', 2],
  PREPARING_STREAM: ['Inițializăm streamingul', 'Agentul verifică desktopul și serviciul care îl transmite către browser.', 3],
  READY: ['Calculator pregătit', 'Apasă „Deschide calculatorul” pentru a accesa desktopul Ubuntu.', 4],
  DISCONNECTED: ['Te poți reconecta', 'Calculatorul rămâne rezervat în perioada de grație. Timpul continuă să se consume.', 4],
  STOPPING: ['Închidem sesiunea', 'Închidem calculatorul și eliberăm resursele. Consumul de ore s-a oprit.', null],
  CLEANING: ['Eliberăm placa video', 'Agentul verifică recuperarea plăcii pentru host și curăță resursele temporare.', null],
  COMPLETED: ['Sesiune încheiată', 'Poți consulta durata în istoricul contului.', null],
  FAILED: ['Sesiunea s-a oprit cu o eroare', 'Revino în dashboard pentru a verifica disponibilitatea calculatorului.', null],
};
const terminalSession = state => ['COMPLETED', 'FAILED'].includes(state);
const usableSession = state => ['READY', 'DISCONNECTED'].includes(state);

function formatTime(seconds) {
  const value = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(value / 3600);
  const minutes = Math.floor(value / 60) % 60;
  const rest = value % 60;
  return [hours ? hours + ' h' : '', minutes ? minutes + ' min' : '',
    rest || !value ? rest + ' s' : ''].filter(Boolean).join(' ');
}
function formatBalance(seconds) {
  const value = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(value / 3600);
  const minutes = Math.floor(value / 60) % 60;
  if (!hours && !minutes) return '0 min';
  return [hours ? hours + ' h' : '', minutes ? minutes + ' min' : ''].filter(Boolean).join(' ');
}
