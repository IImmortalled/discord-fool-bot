import discord
from discord.ext import commands, tasks
import asyncio
import random
from enum import Enum
from typing import List, Dict, Optional, Tuple
import time

intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix='!', intents=intents)

# Карты
class Suit(Enum):
    HEARTS = "♥"
    DIAMONDS = "♦"
    CLUBS = "♣"
    SPADES = "♠"

class Rank(Enum):
    SIX = ("6", 6)
    SEVEN = ("7", 7)
    EIGHT = ("8", 8)
    NINE = ("9", 9)
    TEN = ("10", 10)
    JACK = ("J", 11)
    QUEEN = ("Q", 12)
    KING = ("K", 13)
    ACE = ("A", 14)

class Card:
    def __init__(self, suit: Suit, rank: Rank):
        self.suit = suit
        self.rank = rank
    
    def __str__(self):
        return f"{self.rank.value[0]}{self.suit.value}"
    
    def __repr__(self):
        return str(self)
    
    @property
    def value(self):
        return self.rank.value[1]

# Колода
class Deck:
    def __init__(self):
        self.cards = []
        self.reset()
    
    def reset(self):
        self.cards = []
        for suit in Suit:
            for rank in Rank:
                self.cards.append(Card(suit, rank))
    
    def shuffle(self):
        random.shuffle(self.cards)
    
    def draw(self) -> Optional[Card]:
        if self.cards:
            return self.cards.pop()
        return None
    
    def draw_multiple(self, count: int) -> List[Card]:
        drawn = []
        for _ in range(min(count, len(self.cards))):
            card = self.draw()
            if card:
                drawn.append(card)
        return drawn

# Состояния игры
class GameState(Enum):
    WAITING = "Ожидание игроков"
    IN_PROGRESS = "Игра в процессе"
    ENDED = "Игра завершена"

# Игрок
class Player:
    def __init__(self, user: discord.User):
        self.user = user
        self.hand: List[Card] = []
        self.is_attacker = False
        self.is_defender = False
        self.passed = False
        self.has_taken = False
    
    def __str__(self):
        return self.user.display_name
    
    def add_card(self, card: Card):
        self.hand.append(card)
    
    def add_cards(self, cards: List[Card]):
        self.hand.extend(cards)
    
    def remove_card(self, card: Card) -> bool:
        for c in self.hand:
            if c.suit == card.suit and c.rank == card.rank:
                self.hand.remove(c)
                return True
        return False
    
    def get_card_by_str(self, card_str: str) -> Optional[Card]:
        for card in self.hand:
            if str(card) == card_str:
                return card
        return None
    
    def sort_hand(self):
        self.hand.sort(key=lambda c: (c.suit.value, c.value))
    
    def hand_str(self) -> str:
        self.sort_hand()
        return ", ".join(str(card) for card in self.hand)
    
    def has_cards(self) -> bool:
        return len(self.hand) > 0

# Лобби/игра
class Game:
    def __init__(self, host: discord.User, channel: discord.TextChannel):
        self.host = host
        self.channel = channel
        self.players: List[Player] = [Player(host)]
        self.state = GameState.WAITING
        self.deck = Deck()
        self.trump_suit: Optional[Suit] = None
        self.trump_card: Optional[Card] = None
        self.current_attacker: Optional[Player] = None
        self.current_defender: Optional[Player] = None
        self.table: List[Tuple[Card, Optional[Card]]] = []  # (атакующая, защитная/None)
        self.attack_cards: List[Card] = []
        self.defense_cards: List[Card] = []
        self.turn_order: List[Player] = []
        self.turn_index = 0
        self.max_players = 5
        self.min_players = 2
        self.message_id: Optional[int] = None
        self.last_action_time = time.time()
    
    def add_player(self, user: discord.User) -> bool:
        if len(self.players) >= self.max_players:
            return False
        if any(p.user.id == user.id for p in self.players):
            return False
        self.players.append(Player(user))
        return True
    
    def remove_player(self, user: discord.User) -> bool:
        for player in self.players:
            if player.user.id == user.id:
                self.players.remove(player)
                return True
        return False
    
    def start_game(self) -> bool:
        if len(self.players) < self.min_players:
            return False
        
        self.state = GameState.IN_PROGRESS
        self.deck.reset()
        self.deck.shuffle()
        
        # Определяем козырь
        self.trump_card = self.deck.draw()
        self.trump_suit = self.trump_card.suit if self.trump_card else Suit.SPADES
        
        # Раздаем карты
        for player in self.players:
            player.hand = self.deck.draw_multiple(6)
            player.sort_hand()
            player.is_attacker = False
            player.is_defender = False
            player.passed = False
            player.has_taken = False
        
        # Определяем порядок хода (случайно)
        self.turn_order = self.players.copy()
        random.shuffle(self.turn_order)
        self.turn_index = 0
        
        # Первый атакующий - игрок с младшим козырем
        self._determine_first_attacker()
        
        return True
    
    def _determine_first_attacker(self):
        # Ищем игрока с младшим козырем
        min_trump_value = 15
        first_attacker = None
        
        for player in self.players:
            for card in player.hand:
                if card.suit == self.trump_suit:
                    if card.value < min_trump_value:
                        min_trump_value = card.value
                        first_attacker = player
        
        # Если никто не имеет козырей, берем первого игрока в порядке хода
        if not first_attacker:
            first_attacker = self.turn_order[0]
        
        # Устанавливаем порядок хода так, чтобы first_attacker был первым
        while self.turn_order[0] != first_attacker:
            self.turn_order.append(self.turn_order.pop(0))
        
        self.current_attacker = first_attacker
        self.current_defender = self._get_next_player(first_attacker)
        self.current_attacker.is_attacker = True
        self.current_defender.is_defender = True
    
    def _get_next_player(self, current: Player) -> Player:
        if not self.turn_order:
            return current
        idx = self.turn_order.index(current)
        return self.turn_order[(idx + 1) % len(self.turn_order)]
    
    def can_attack(self, player: Player, card: Card) -> bool:
        # Проверяем, может ли карта быть использована для атаки
        if not self.table:
            return True
        
        # Можно подкидывать карты того же достоинства, что уже лежат на столе
        table_ranks = {c[0].rank for c in self.table}
        return card.rank in table_ranks
    
    def attack(self, player: Player, card: Card) -> bool:
        if player != self.current_attacker and not self.attack_cards:
            return False
        
        if not player.remove_card(card):
            return False
        
        self.table.append((card, None))
        self.attack_cards.append(card)
        self.last_action_time = time.time()
        return True
    
    def can_defend(self, player: Player, attack_card: Card, defense_card: Card) -> bool:
        # Защита: карта должна быть той же масти, но старше, или быть козырем
        if defense_card.suit == attack_card.suit:
            return defense_card.value > attack_card.value
        elif defense_card.suit == self.trump_suit:
            return attack_card.suit != self.trump_suit
        return False
    
    def defend(self, player: Player, attack_card_str: str, defense_card_str: str) -> bool:
        if player != self.current_defender:
            return False
        
        # Находим атакующую карту на столе
        attack_card = None
        table_index = -1
        for i, (att, def_card) in enumerate(self.table):
            if str(att) == attack_card_str and def_card is None:
                attack_card = att
                table_index = i
                break
        
        if not attack_card:
            return False
        
        defense_card = player.get_card_by_str(defense_card_str)
        if not defense_card:
            return False
        
        if not self.can_defend(player, attack_card, defense_card):
            return False
        
        if not player.remove_card(defense_card):
            return False
        
        self.table[table_index] = (attack_card, defense_card)
        self.defense_cards.append(defense_card)
        self.last_action_time = time.time()
        return True
    
    def take_cards(self, player: Player) -> bool:
        if player != self.current_defender:
            return False
        
        # Забираем все карты со стола
        for attack_card, defense_card in self.table:
            player.add_card(attack_card)
            if defense_card:
                player.add_card(defense_card)
        
        player.has_taken = True
        self._end_turn()
        self.last_action_time = time.time()
        return True
    
    def pass_turn(self, player: Player) -> bool:
        if player != self.current_attacker or not self.attack_cards:
            return False
        
        player.passed = True
        self.last_action_time = time.time()
        return True
    
    def _end_turn(self):
        # Очищаем стол
        self.table.clear()
        self.attack_cards.clear()
        self.defense_cards.clear()
        
        # Сбрасываем флаги
        for player in self.players:
            player.is_attacker = False
            player.is_defender = False
            player.passed = False
            player.has_taken = False
        
        # Добираем карты
        self._replenish_hands()
        
        # Определяем следующего атакующего
        if self.current_defender.has_taken:
            # Защищавшийся взял карты, он становится атакующим
            next_attacker = self.current_defender
        else:
            # Ищем следующего не выбывшего игрока
            next_attacker = self._get_next_player(self.current_defender)
        
        self.current_attacker = next_attacker
        self.current_defender = self._get_next_player(next_attacker)
        self.current_attacker.is_attacker = True
        self.current_defender.is_defender = True
    
    def _replenish_hands(self):
        # Добираем карты до 6 у всех игроков
        for player in self.turn_order:
            while len(player.hand) < 6 and self.deck.cards:
                card = self.deck.draw()
                if card:
                    player.add_card(card)
            player.sort_hand()
    
    def check_game_over(self) -> Optional[Player]:
        # Проверяем, остались ли карты в колоде и у игроков
        active_players = [p for p in self.players if p.has_cards()]
        
        if len(active_players) == 1:
            return active_players[0]  # Проигравший (дурак)
        
        if not self.deck.cards:
            # Колода пуста, проверяем игроков без карт
            players_without_cards = [p for p in self.players if not p.has_cards()]
            if len(players_without_cards) == len(self.players) - 1:
                # Остался один игрок с картами
                remaining_player = [p for p in self.players if p.has_cards()][0]
                return remaining_player  # Проигравший
        
        return None
    
    def get_game_info(self) -> str:
        info = f"**Игра в Дурака**\n"
        info += f"Козырь: {self.trump_suit.value if self.trump_suit else 'Не определен'}\n"
        info += f"Карт в колоде: {len(self.deck.cards)}\n\n"
        
        for player in self.players:
            role = ""
            if player == self.current_attacker:
                role = "⚔️ Атакующий"
            elif player == self.current_defender:
                role = "🛡️ Защищающийся"
            
            info += f"{player.user.display_name} ({len(player.hand)} карт) {role}\n"
        
        return info
    
    def get_table_info(self) -> str:
        if not self.table:
            return "Стол пуст"
        
        table_str = "**На столе:**\n"
        for i, (attack, defense) in enumerate(self.table):
            if defense:
                table_str += f"{i+1}. {attack} → {defense}\n"
            else:
                table_str += f"{i+1}. {attack} → ?\n"
        
        return table_str

# Менеджер игр
class GameManager:
    def __init__(self):
        self.games: Dict[int, Game] = {}  # channel_id -> Game
        self.player_games: Dict[int, int] = {}  # user_id -> channel_id
    
    def create_game(self, host: discord.User, channel: discord.TextChannel) -> Game:
        game = Game(host, channel)
        self.games[channel.id] = game
        self.player_games[host.id] = channel.id
        return game
    
    def get_game(self, channel_id: int) -> Optional[Game]:
        return self.games.get(channel_id)
    
    def get_player_game(self, user_id: int) -> Optional[Game]:
        channel_id = self.player_games.get(user_id)
        return self.games.get(channel_id) if channel_id else None
    
    def end_game(self, channel_id: int):
        if channel_id in self.games:
            game = self.games[channel_id]
            for player in game.players:
                if player.user.id in self.player_games:
                    del self.player_games[player.user.id]
            del self.games[channel_id]

manager = GameManager()

@bot.event
async def on_ready():
    print(f'Бот {bot.user} запущен!')
    check_inactive_games.start()

@tasks.loop(minutes=5)
async def check_inactive_games():
    current_time = time.time()
    to_remove = []
    
    for channel_id, game in manager.games.items():
        if current_time - game.last_action_time > 1800:  # 30 минут бездействия
            to_remove.append(channel_id)
    
    for channel_id in to_remove:
        game = manager.games[channel_id]
        try:
            await game.channel.send("Игра была завершена из-за неактивности.")
        except:
            pass
        manager.end_game(channel_id)

@bot.command(name="дурак_правила")
async def rules(ctx):
    """Показать правила игры"""
    rules_text = """
    **🎮 Правила игры в Дурака (подкидного):**
    
    **Цель игры:** Избавиться от всех карт раньше других игроков.
    
    **Основные правила:**
    1. Играют от 2 до 5 человек
    2. Каждому раздается по 6 карт
    3. Определяется козырь (последняя карта в колоде)
    4. Первый ход делает игрок с младшим козырем
    
    **Ход игры:**
    - **Атакующий** ходит одной или несколькими картами одинакового достоинства
    - **Защищающийся** должен отбить каждую атакующую карту:
      * Картой той же масти, но старшего достоинства
      * ИЛИ козырем (если атакующая карта не козырь)
    - Другие игроки могут **подкидывать** карты того же достоинства, что уже на столе
    
    **Варианты действий:**
    - ✅ **Отбиться** - отбить все карты
    - 🛑 **Взять** - взять все карты со стола (становишься следующим атакующим)
    - ⏭️ **Пас** - атакующий может пропустить подкидывание
    
    **Конец игры:**
    - Игрок, оставшийся с картами последним - **Дурак**
    - Игроки без карт выходят из игры
    
    **Команды игры:**
    `!дурак_создать` - создать лобби
    `!дурак_пригласить @игрок` - пригласить игрока
    `!дурак_старт` - начать игру
    `!дурак_бить атака защита` - отбить карту (например: `!дурак_бить ♥6 ♦7`)
    `!дурак_ход карта` - сделать ход (например: `!дурак_ход ♥6`)
    `!дурак_взять` - взять карты со стола
    `!дурак_пас` - пропустить подкидывание
    `!дурак_сдать` - сдаться
    """
    await ctx.send(rules_text)

@bot.command(name="дурак_создать")
async def create_game(ctx):
    """Создать новую игру"""
    existing_game = manager.get_player_game(ctx.author.id)
    if existing_game:
        await ctx.send(f"Вы уже находитесь в игре в канале {existing_game.channel.mention}")
        return
    
    game = manager.create_game(ctx.author, ctx.channel)
    await ctx.send(f"🎮 **Лобби создано!**\n"
                   f"Создатель: {ctx.author.mention}\n"
                   f"Игроков: 1/{game.max_players}\n"
                   f"Используйте `!дурак_приглашить @игрок` чтобы пригласить друзей\n"
                   f"Используйте `!дурак_старт` чтобы начать игру\n"
                   f"Используйте `!дурак_правила` чтобы увидеть правила")

@bot.command(name="дурак_пригласить")
async def invite_player(ctx, member: discord.Member):
    """Пригласить игрока в лобби"""
    game = manager.get_game(ctx.channel.id)
    if not game:
        await ctx.send("В этом канале нет активного лобби. Создайте его командой `!дурак_создать`")
        return
    
    if game.state != GameState.WAITING:
        await ctx.send("Игра уже началась! Дождитесь окончания текущей игры.")
        return
    
    if game.host.id != ctx.author.id:
        await ctx.send("Только создатель лобби может приглашать игроков!")
        return
    
    if game.add_player(member):
        manager.player_games[member.id] = ctx.channel.id
        await ctx.send(f"✅ {member.mention} приглашен в игру! Игроков: {len(game.players)}/{game.max_players}")
    else:
        await ctx.send("Не удалось добавить игрока. Возможно, лобби заполнено или игрок уже в игре.")

@bot.command(name="дурак_старт")
async def start_game(ctx):
    """Начать игру"""
    game = manager.get_game(ctx.channel.id)
    if not game:
        await ctx.send("В этом канале нет активного лобби. Создайте его командой `!дурак_создать`")
        return
    
    if game.host.id != ctx.author.id:
        await ctx.send("Только создатель лобби может начать игру!")
        return
    
    if game.state != GameState.WAITING:
        await ctx.send("Игра уже началась!")
        return
    
    if game.start_game():
        await ctx.send(f"🎮 **Игра началась!**\n"
                      f"Козырь: **{game.trump_suit.value}**\n"
                      f"Первый атакующий: {game.current_attacker.user.mention}\n"
                      f"Защищающийся: {game.current_defender.user.mention}\n\n"
                      f"Используйте `!дурак_ход карта` чтобы сделать ход\n"
                      f"Используйте `!дурак_бить атака защита` чтобы отбить карту\n"
                      f"Используйте `!дурак_взять` чтобы взять карты\n"
                      f"Используйте `!дурак_пас` чтобы пропустить подкидывание")
        
        # Отправляем карты игрокам в ЛС
        for player in game.players:
            try:
                await player.user.send(f"**Ваши карты:** {player.hand_str()}\n"
                                      f"Козырь: {game.trump_suit.value}")
            except:
                pass  # Не удалось отправить в ЛС
        
        await _update_game_status(game)
    else:
        await ctx.send(f"Недостаточно игроков! Минимум {game.min_players} игрока.")

@bot.command(name="дурак_ход")
async def play_card(ctx, card_str: str):
    """Сделать ход картой"""
    game = manager.get_player_game(ctx.author.id)
    if not game:
        await ctx.send("Вы не в игре!")
        return
    
    if game.state != GameState.IN_PROGRESS:
        await ctx.send("Игра еще не началась или уже завершена!")
        return
    
    player = next((p for p in game.players if p.user.id == ctx.author.id), None)
    if not player:
        await ctx.send("Вы не участвуете в этой игре!")
        return
    
    # Проверяем, может ли игрок атаковать
    if player != game.current_attacker and not (player.passed and len(game.attack_cards) > 0):
        await ctx.send("Сейчас не ваш ход!")
        return
    
    card = player.get_card_by_str(card_str)
    if not card:
        await ctx.send("У вас нет такой карты!")
        return
    
    if not game.can_attack(player, card):
        await ctx.send("Эту карту нельзя подкинуть сейчас!")
        return
    
    if game.attack(player, card):
        await ctx.send(f"✅ {player.user.mention} подкидывает {card_str}")
        await _update_game_status(game)
        
        # Проверяем конец игры
        loser = game.check_game_over()
        if loser:
            await _end_game(game, loser)
    else:
        await ctx.send("Не удалось сделать ход!")

@bot.command(name="дурак_бить")
async def defend_card(ctx, attack_card: str, defense_card: str):
    """Отбить карту"""
    game = manager.get_player_game(ctx.author.id)
    if not game:
        await ctx.send("Вы не в игре!")
        return
    
    if game.state != GameState.IN_PROGRESS:
        await ctx.send("Игра еще не началась или уже завершена!")
        return
    
    player = next((p for p in game.players if p.user.id == ctx.author.id), None)
    if not player:
        await ctx.send("Вы не участвуете в этой игре!")
        return
    
    if player != game.current_defender:
        await ctx.send("Сейчас не ваша очередь защищаться!")
        return
    
    if game.defend(player, attack_card, defense_card):
        await ctx.send(f"✅ {player.user.mention} отбивает {attack_card} картой {defense_card}")
        await _update_game_status(game)
        
        # Если все карты отбиты, заканчиваем ход
        if all(def_card is not None for _, def_card in game.table):
            game._end_turn()
            await ctx.send("🎉 Все карты отбиты! Ход завершен.")
            await _update_game_status(game)
    else:
        await ctx.send("Не удалось отбить карту! Проверьте правильность карт.")

@bot.command(name="дурак_взять")
async def take_cards(ctx):
    """Взять карты со стола"""
    game = manager.get_player_game(ctx.author.id)
    if not game:
        await ctx.send("Вы не в игре!")
        return
    
    if game.state != GameState.IN_PROGRESS:
        await ctx.send("Игра еще не началась или уже завершена!")
        return
    
    player = next((p for p in game.players if p.user.id == ctx.author.id), None)
    if not player:
        await ctx.send("Вы не участвуете в этой игре!")
        return
    
    if game.take_cards(player):
        await ctx.send(f"🛑 {player.user.mention} берет все карты со стола!")
        await _update_game_status(game)
    else:
        await ctx.send("Не удалось взять карты!")

@bot.command(name="дурак_пас")
async def pass_turn(ctx):
    """Пропустить подкидывание"""
    game = manager.get_player_game(ctx.author.id)
    if not game:
        await ctx.send("Вы не в игре!")
        return
    
    if game.state != GameState.IN_PROGRESS:
        await ctx.send("Игра еще не началась или уже завершена!")
        return
    
    player = next((p for p in game.players if p.user.id == ctx.author.id), None)
    if not player:
        await ctx.send("Вы не участвуете в этой игре!")
        return
    
    if game.pass_turn(player):
        await ctx.send(f"⏭️ {player.user.mention} пропускает подкидывание")
        
        # Если все атакующие спасовали, заканчиваем ход
        attackers = [p for p in game.players if p != game.current_defender]
        if all(p.passed for p in attackers):
            game._end_turn()
            await ctx.send("🔄 Все атакующие спасовали! Ход завершен.")
            await _update_game_status(game)
    else:
        await ctx.send("Не удалось пропустить ход!")

@bot.command(name="дурак_сдать")
async def surrender(ctx):
    """Сдаться"""
    game = manager.get_player_game(ctx.author.id)
    if not game:
        await ctx.send("Вы не в игре!")
        return
    
    if game.state != GameState.IN_PROGRESS:
        await ctx.send("Игра еще не началась или уже завершена!")
        return
    
    # Помечаем игрока как проигравшего
    await ctx.send(f"🏳️ {ctx.author.mention} сдается! Он становится Дураком.")
    await _end_game(game, next((p for p in game.players if p.user.id == ctx.author.id), None))

@bot.command(name="дурак_статус")
async def game_status(ctx):
    """Показать статус игры"""
    game = manager.get_game(ctx.channel.id)
    if not game:
        await ctx.send("В этом канале нет активной игры!")
        return
    
    await _update_game_status(game)

async def _update_game_status(game: Game):
    """Обновить статус игры в чате"""
    status = game.get_game_info()
    status += "\n" + game.get_table_info()
    
    if game.state == GameState.IN_PROGRESS:
        status += f"\n\n**Сейчас ход:**\n"
        status += f"Атакующий: {game.current_attacker.user.mention}\n"
        status += f"Защищающийся: {game.current_defender.user.mention}"
    
    try:
        if game.message_id:
            message = await game.channel.fetch_message(game.message_id)
            await message.edit(content=status)
        else:
            message = await game.channel.send(status)
            game.message_id = message.id
    except:
        message = await game.channel.send(status)
        game.message_id = message.id

async def _end_game(game: Game, loser: Optional[Player]):
    """Завершить игру"""
    if loser:
        await game.channel.send(f"🎉 **Игра окончена!**\n"
                              f"🏆 **Дурак:** {loser.user.mention}\n"
                              f"Остальные игроки выиграли!")
    
    # Отправляем финальные карты
    for player in game.players:
        try:
            await player.user.send(f"**Финальные карты:** {player.hand_str()}")
        except:
            pass
    
    game.state = GameState.ENDED
    manager.end_game(game.channel.id)

@bot.command(name="дурак_выход")
async def leave_game(ctx):
    """Покинуть игру"""
    game = manager.get_player_game(ctx.author.id)
    if not game:
        await ctx.send("Вы не в игре!")
        return
    
    if game.state == GameState.IN_PROGRESS:
        await ctx.send("Нельзя выйти во время игры! Используйте `!дурак_сдать` чтобы сдаться.")
        return
    
    if game.remove_player(ctx.author.id):
        del manager.player_games[ctx.author.id]
        await ctx.send(f"✅ {ctx.author.mention} вышел из лобби")
        
        if len(game.players) == 0:
            manager.end_game(game.channel.id)
            await ctx.send("Лобби закрыто, так как все игроки вышли.")
        elif game.host.id == ctx.author.id:
            # Если вышел создатель, назначаем нового
            game.host = game.players[0].user
            await ctx.send(f"Новый создатель лобби: {game.host.mention}")
    else:
        await ctx.send("Не удалось выйти из игры!")

# Обработка ошибок
@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.MissingRequiredArgument):
        await ctx.send(f"Пропущен аргумент! Используйте `!помощь {ctx.command.name}` для справки.")
    elif isinstance(error, commands.BadArgument):
        await ctx.send("Неверный аргумент!")
    else:
        await ctx.send(f"Произошла ошибка: {str(error)}")

@bot.command(name="дурак_помощь")
async def help_command(ctx):
    """Показать все команды"""
    help_text = """
    **🎮 Команды для игры в Дурака:**
    
    **Лобби:**
    `!дурак_создать` - создать лобби
    `!дурак_пригласить @игрок` - пригласить игрока
    `!дурак_выход` - выйти из лобби
    `!дурак_старт` - начать игру
    
    **Игровой процесс:**
    `!дурак_ход карта` - сделать ход (например: `!дурак_ход ♥6`)
    `!дурак_бить атака защита` - отбить карту (например: `!дурак_бить ♥6 ♦7`)
    `!дурак_взять` - взять карты со стола
    `!дурак_пас` - пропустить подкидывание
    `!дурак_сдать` - сдаться
    
    **Информация:**
    `!дурак_статус` - показать статус игры
    `!дурак_правила` - показать правила игры
    `!дурак_помощь` - показать это сообщение
    
    **Обозначения карт:**
    ♥ - червы
    ♦ - бубны
    ♣ - трефы
    ♠ - пики
    Карты: 6, 7, 8, 9, 10, J, Q, K, A
    """
    await ctx.send(help_text)

# Запуск бота
if __name__ == "__main__":
    # Ваш токен Discord бота
    TOKEN = "MTQ0NTEyNDQwODAxNTQ1ODM3Ng.GqakTe.UuIOCr--vG8vbtdIv0PXMgQ-WvL6lUIwY50nJc"
    bot.run(TOKEN)