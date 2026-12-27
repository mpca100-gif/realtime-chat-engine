// Real-Time Chat & Presence Engine (demo backend)
// Full stack: Node + Express + Socket.io + Redis + React.
// This runnable version keeps rooms/messages/presence in memory;
// production stores presence in Redis and uses the Socket.io Redis
// adapter (pub/sub) so multiple server instances stay in sync.
// Run: npm install express socket.io && node server.js
const express = require('express');
const http = require('http');
const { Server } = require('socket.io');

const app = express();
app.use(express.json());
const server = http.createServer(app);
const io = new Server(server, { cors: { origin: '*' } });

const rooms = new Map();    // room -> { members: Map<socketId, username>, messages: [] }
let nextMessageId = 1;

function getRoom(name) {
  if (!rooms.has(name)) rooms.set(name, { members: new Map(), messages: [] });
  return rooms.get(name);
}

function broadcastPresence(room) {
  const users = [...getRoom(room).members.values()];
  io.to(room).emit('presence', { room, online: users, count: users.length });
}

app.get('/health', (req, res) => res.json({ status: 'ok', service: 'realtime-chat-engine' }));

app.get('/api/rooms', (req, res) => {
  res.json([...rooms.entries()].map(([name, r]) => ({
    room: name, members: r.members.size, messages: r.messages.length,
  })));
});

app.get('/api/rooms/:room/messages', (req, res) => {
  res.json(getRoom(req.params.room).messages);
});

io.on('connection', (socket) => {
  socket.on('join_room', ({ room, username }) => {
    socket.data.room = room;
    socket.data.username = username;
    socket.join(room);
    getRoom(room).members.set(socket.id, username);  // presence: online
    socket.emit('history', getRoom(room).messages);
    broadcastPresence(room);
  });

  socket.on('send_message', ({ room, text }) => {
    const message = {
      id: nextMessageId++,
      room,
      sender: socket.data.username || 'anonymous',
      text,
      timestamp: new Date().toISOString(),
      readBy: [],
    };
    getRoom(room).messages.push(message);
    io.to(room).emit('new_message', message);
  });

  socket.on('typing', ({ room }) => {
    socket.to(room).emit('typing', { username: socket.data.username });
  });

  socket.on('stop_typing', ({ room }) => {
    socket.to(room).emit('stop_typing', { username: socket.data.username });
  });

  socket.on('mark_read', ({ room, messageId }) => {
    const message = getRoom(room).messages.find((m) => m.id === messageId);
    if (message && !message.readBy.includes(socket.data.username)) {
      message.readBy.push(socket.data.username);  // read receipt
      io.to(room).emit('read_receipt', { messageId, readBy: message.readBy });
    }
  });

  socket.on('disconnect', () => {
    const room = socket.data.room;
    if (room && rooms.has(room)) {
      getRoom(room).members.delete(socket.id);  // presence: offline
      broadcastPresence(room);
    }
  });
});

const PORT = process.env.PORT || 5000;
server.listen(PORT, () => console.log('Chat engine listening on port ' + PORT));
